import os
import sys
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.models.chat import Base, CleaningDecision, RawChat, StagingConversation as Stage
from app.routers.admin import PreprocessRequest, get_admin_stats, preprocess_sessions
from app.services.admin import AdminService, MIN_TIMESTAMP
from app.services.duplicate_audit import audit_duplicates
from app.services.filter import DataFilter
from app.services.etl import WeChatETL


class RuleTests(unittest.TestCase):
    def test_short_and_noise(self):
        f = DataFilter()
        for text in ('太贵了', '能退吗', '多少钱', '包邮吗', '有货吗'):
            self.assertTrue(f.should_include(text)[0], text)
        for text in ('嗯嗯', '谢谢', '刷单有优惠', '😂😂😂😂😂', '<msg>付款</msg>'):
            self.assertFalse(f.should_include(text)[0], text)
        self.assertFalse(f.clean_message('多少钱', 3)[0])
        self.assertFalse(f.clean_message('多少钱', 10000)[0])
        self.assertFalse(f.clean_message('多少钱', None)[0])

    def test_mixed_pii_and_pii_only(self):
        f = DataFilter()
        for value in ('13800000000', '138 0000 0000', '１３８００００００００',
                      '12345619990901123X', '6222021234561234', 'a@example.com',
                      '微信号:wxid_test123', 'IP:10.0.1.2', '密码:test1234',
                      '收件人:张三', '地址:测试街道15号', 'sk-0123456789abcdef'):
            text, _, masked = f.clean_message('请确认发货时间，' + value, 1)
            self.assertTrue(masked, value)
            self.assertNotIn(value, text)
            self.assertIn('发货', text)
        self.assertFalse(f.clean_message('我的手机号码是13800000000', 1)[0])
        self.assertFalse(f.should_include('明天可以发货吗 13800000000')[0])

    def test_duplicate_candidates(self):
        text = '客户:这款保温杯的保温效果怎么样，可以保温多久？\n客服:亲亲您好，我们的这款产品可以保温十二个小时。'
        rows = [(1, text), (2, text), (3, text + '哦'), (4, '保温时间有多长？')]
        matches = audit_duplicates(rows)
        self.assertEqual([m['method'] for m in matches], ['exact', 'minhash'])
        self.assertEqual(audit_duplicates(rows, embed=lambda xs: [[1., 0.]] * len(xs))[-1]['method'], 'semantic')
        with self.assertRaises(ValueError):
            audit_duplicates(rows, embed=lambda xs: [[0., 0.]] * len(xs))


class CleaningTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite:///:memory:')
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine, autoflush=False)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

    def add(self, text, offset=0, me=False, sid='a', kind=1):
        msg = RawChat(session_id=sid, timestamp=MIN_TIMESTAMP + offset,
                      content=text, is_sender=me, msg_type=kind, sender_name='原始姓名')
        self.db.add(msg)
        self.db.commit()
        return msg.id

    def run_batch(self, **args):
        return preprocess_sessions(PreprocessRequest(**args), self.db)

    def test_window_roles_retries_and_raw_immutable(self):
        ids = [self.add('多少钱'), self.add('多少钱'), self.add('128', 300, True)]
        self.add('太贵了', 601)
        self.add('哈哈', 602)
        result = self.run_batch()
        self.assertEqual(result['total_created'], 2)
        self.assertEqual(result['metrics']['duplicate'], 1)
        stage = self.db.query(Stage).order_by(Stage.id).first()
        self.assertEqual(stage.source_message_ids, ids)
        self.assertEqual(stage.cleaned_text, '客户: 多少钱\n客服: 128')
        self.assertNotIn('原始姓名', str(stage.conversation_json))
        self.assertEqual(self.db.query(RawChat).filter_by(status='pending').count(), 5)
        self.assertEqual(self.run_batch()['processed'], 0)
        self.assertEqual(get_admin_stats(self.db)['sessions']['unprocessed'], 0)
        with self.assertRaises(ValidationError):
            PreprocessRequest(window_seconds=0)

    def test_preview_is_read_only_and_matches_commit(self):
        self.add('明天发货请联系 13800000000')
        self.add('谢谢')
        with patch.object(AdminService, '_stage_block', side_effect=AssertionError):
            preview = self.run_batch(preview=True)
        self.assertEqual(preview['failed'], 0)
        self.assertEqual(self.db.query(Stage).count(), 0)
        self.assertEqual(self.db.query(CleaningDecision).count(), 0)
        real = self.run_batch()
        self.assertEqual(preview['metrics'], real['metrics'])
        self.assertEqual(real['metrics']['masked'], 1)
        self.assertNotIn('13800000000', self.db.query(Stage).one().original_text)
        self.assertIn('13800000000', self.db.query(RawChat).order_by(RawChat.id).first().content)
        self.add('现在准备发货', 20, True)
        before = self.db.query(Stage).one().cleaned_text
        self.assertEqual(self.run_batch(preview=True)['metrics']['extended'], 1)
        self.assertEqual(self.db.query(Stage).one().cleaned_text, before)
        self.assertEqual(self.db.query(CleaningDecision).count(), 2)

    def test_context_and_different_roles(self):
        self.add('可以')
        self.add('能退吗')
        self.add('可以', 1, True)
        self.add('明天可以发货吗', 2, False)
        self.add('明天可以发货吗', 3, True)
        self.add('收到', 4)
        result = self.run_batch()
        self.assertEqual(result['metrics']['kept'], 4)
        self.assertEqual(len(self.db.query(Stage).one().conversation_json), 4)

    def test_incremental_and_review_freeze(self):
        self.add('多少钱')
        self.run_batch()
        self.add('128', 20, True)
        self.assertEqual(get_admin_stats(self.db)['sessions']['unprocessed'], 1)
        self.assertEqual(self.run_batch()['metrics']['extended'], 1)
        stage = self.db.query(Stage).one()
        self.assertIn('128', stage.cleaned_text)
        stage.status = 'approved'
        self.db.commit()
        self.add('有优惠吗', 20)
        self.assertEqual(self.run_batch()['total_created'], 1)
        self.assertNotIn('优惠', stage.cleaned_text)
        pending = self.db.query(Stage).filter_by(status='pending').one()
        pending.human_notes = '人工备注'
        self.db.commit()
        self.add('现在有优惠', 21, True)
        self.assertEqual(self.run_batch()['total_created'], 1)
        self.assertEqual(pending.human_notes, '人工备注')
        self.add('补录的商品咨询', 5)
        self.assertEqual(self.run_batch()['total_created'], 1)
        self.assertEqual(self.db.query(CleaningDecision).count(), 5)

    def test_preexisting_stage_and_filtered_session(self):
        first = self.add('多少钱')
        self.db.add(Stage(session_id='a', status='approved', source_message_ids=[first],
                          original_text='原文', cleaned_text='人工编辑', start_time=MIN_TIMESTAMP,
                          end_time=MIN_TIMESTAMP))
        self.add('能退吗', 0)
        self.add('谢谢', sid='b')
        self.add('有优惠吗', sid='g@chatroom')
        self.add('有优惠吗', -1, sid='c')
        result = self.run_batch(limit=1)
        self.assertTrue(result['has_more'])
        self.assertEqual(result['metrics']['existing'], 1)
        self.assertEqual(result['total_created'], 1)
        self.assertEqual(self.run_batch()['total_created'], 0)
        self.assertEqual(self.run_batch()['total'], 0)
        self.assertEqual(self.db.query(Stage).count(), 2)

    def test_generated_data_end_to_end(self):
        generator = Path(__file__).resolve().parents[2] / 'scripts' / 'generate_fake_data.py'
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run([sys.executable, '-B', str(generator), folder], check=True,
                           stdout=subprocess.DEVNULL)
            etl = WeChatETL(folder)
            etl.load_contacts()
            self.assertEqual(etl.process_messages(self.db, 0), 6000)
            self.assertEqual(etl.process_messages(self.db, 0), 0)
        counts = Counter()
        for _ in range(4):
            result = self.run_batch(limit=50)
            self.assertEqual((result['processed'], result['failed']), (50, 0))
            counts.update(result['metrics'])
        self.assertEqual(self.run_batch()['processed'], 0)
        self.assertEqual(self.db.query(CleaningDecision).count(), 6000)
        stages = self.db.query(Stage).order_by(Stage.id).all()
        ids = [i for s in stages for i in s.source_message_ids]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), counts['kept'] + counts['duplicate'])
        both = sum(len(s.conversation_json) > 1 for s in stages)
        pairs = audit_duplicates((s.id, s.cleaned_text) for s in stages)
        print('cleaning:', dict(counts), 'blocks:', len(stages), 'two-sided:', both,
              'audit:', dict(Counter(m['method'] for m in pairs)))

    def test_failed_session_does_not_advance(self):
        self.add('多少钱')
        self.add('能退吗', sid='b')
        original = AdminService._stage_block

        def fail_one(service, block, sid, window):
            if sid == 'a':
                raise RuntimeError('private test')
            return original(service, block, sid, window)

        with patch.object(AdminService, '_stage_block', fail_one):
            result = self.run_batch()
        self.assertEqual((result['failed'], result['processed']), (1, 1))
        self.assertNotIn('private test', str(result))
        self.assertEqual(self.db.query(CleaningDecision).count(), 1)
        self.assertEqual(self.run_batch()['total_created'], 1)
        self.assertEqual(self.db.query(Stage).count(), 2)
