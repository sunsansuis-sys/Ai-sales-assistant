"""文件型 SQLite 验证跨连接领取、故障回滚和断点续跑。"""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.deps import require_admin
from app.models.chat import RawChat, CleaningDecision, StagingConversation as Stage, KnowledgeChunk as Chunk
from app.models.database import Base, get_db
from app.models.job import Job, drafts
from app.routers.jobs import router
from app.services.admin import MIN_TIMESTAMP
from app.services.embedding import get_embedding_service
from app.services.jobs import work_once, claim, execute_batch, LeaseLost


class JobTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.engine = create_engine('sqlite:///' + (Path(root) / 'jobs.sqlite').as_posix())
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.factory = sessionmaker(self.engine, autoflush=False)
        self.settings = get_settings()
        self.enterContext(patch.multiple(self.settings, embedding_api_key='', ark_api_key='',
                                         deepseek_api_key='', openai_api_key=''))
        self.app = FastAPI()
        self.app.include_router(router)

        def session():
            with self.factory() as db:
                yield db

        self.app.dependency_overrides[get_db] = session
        self.app.dependency_overrides[require_admin] = lambda: SimpleNamespace(id=1)
        self.client = self.enterContext(TestClient(self.app))
        self.url = '/api/admin/jobs'

    def submit(self, kind='clean', **kw):
        r = self.client.post(self.url, json=dict(kind=kind, **kw))
        self.assertEqual(r.status_code, 202, r.text)
        self.id = r.json()['id']
        return r.json()

    def job(self):
        return self.client.get(f'{self.url}/{self.id}').json()

    def action(self, name):
        r = self.client.post(f'{self.url}/{self.id}/{name}')
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def drain(self):
        for _ in range(80):
            if not work_once(self.factory):
                return self.job()
        self.fail('worker loop did not finish')

    def raw(self, n=5, offset=0):
        with self.factory.begin() as db:
            for i in range(offset, offset+n):
                db.add(RawChat(session_id='private_id', msg_type=1, content='商品现在多少钱' if i % 2 == 0 else '现在只要一百元',
                               timestamp=MIN_TIMESTAMP + i // 2, is_sender=bool(i % 2)))

    def stages(self, n, status='approved'):
        with self.factory.begin() as db:
            for i in range(n):
                body = '客户问这款商品什么时候可以发货，客服回答将在四十八小时内发货。' + str(i)
                db.add(Stage(original_text=body, cleaned_text=body, session_id='private_id', status=status,
                             start_time=MIN_TIMESTAMP, end_time=MIN_TIMESTAMP+1, source_message_ids=[i],
                             conversation_json=[dict(role='user', content='多少钱'), dict(role='assistant', content='两百元')]))
            db.add(Chunk(chunk_type='labeled', content_block='old'))
            db.add(Chunk(chunk_type='chat', content_block='chat'))

    def test_admin_permissions_limits_and_unique_slot(self):
        self.assertEqual(self.client.post(self.url, json={'kind':'annotate','limit':0}).status_code, 422)
        self.assertEqual(self.client.post(self.url, json={'kind':'annotate','limit':5}).status_code, 409)
        self.assertEqual(self.submit()['state'], 'queued')
        self.assertEqual(self.client.post(self.url, json={'kind':'clean'}).status_code, 409)
        self.assertEqual(self.action('pause')['state'], 'paused')
        self.assertFalse(work_once(self.factory))
        self.assertEqual(self.action('cancel')['state'], 'cancelled')
        self.submit()
        self.assertEqual(self.drain()['state'], 'completed')
        self.assertEqual(self.client.post(f'{self.url}/{self.id}/resume').status_code, 409)
        del self.app.dependency_overrides[require_admin]
        self.assertEqual(self.client.get(self.url).status_code, 401)
        self.assertEqual(self.client.post(self.url, json={'kind':'clean'}).status_code, 401)

    def test_keyset_across_pages_restart_and_new_arrivals(self):
        self.raw()
        self.submit(batch_size=2)
        work_once(self.factory)
        work_once(self.factory)
        self.assertEqual(self.action('pause')['processed'], 2)
        self.raw(1, 5)
        self.factory = sessionmaker(self.engine, autoflush=False)
        self.action('resume')
        result = self.drain()
        self.assertEqual((result['processed'], result['total'], result['metrics']['created']), (5, 5, 1))
        self.assertNotIn('private_id', json.dumps(result))
        self.submit(batch_size=1)
        self.assertEqual(self.drain()['processed'], 1)
        with self.factory() as db:
            self.assertEqual(db.query(CleaningDecision).count(), 6)
            self.assertEqual(db.query(Stage).one().source_message_ids, list(range(1, 7)))

    def test_stale_worker_cannot_overwrite_new_lease(self):
        self.raw()
        self.submit()
        work_once(self.factory)
        old = claim(self.factory)
        self.assertIsNone(claim(self.factory))
        with self.factory.begin() as db:
            db.get(Job, self.id).available_at = 0
        latest = claim(self.factory)
        self.assertNotEqual(old.owner, latest.owner)
        with self.factory() as db, self.assertRaises(LeaseLost):
            execute_batch(db, old)
        self.assertEqual(self.action('cancel')['requested'], 'cancelled')
        with self.factory() as db:
            execute_batch(db, latest)
        self.assertEqual(self.job()['state'], 'cancelled')
        self.assertFalse(work_once(self.factory))

    def test_parallel_workers_only_one_winner(self):
        self.submit()
        with ThreadPoolExecutor(max_workers=4) as pool:
            workers = list(pool.map(claim, [self.factory] * 4))
        self.assertEqual(sum(w is not None for w in workers), 1)

    def test_provider_indices_cannot_silently_swap_documents(self):
        self.settings.embedding_api_key = 'local'
        service = get_embedding_service()
        with patch('requests.post') as post:
            post.return_value.status_code = 200
            rows = [dict(index=1, embedding=[2]), dict(index=0, embedding=[1])]
            post.return_value.json.return_value = dict(data=rows)
            self.assertEqual(service.embed_texts(['first', 'second']), [[1], [2]])
            rows[0]['index'] = 0
            with self.assertRaises(ValueError):
                service.embed_texts(['first', 'second'])

    def test_fault_after_writes_rolls_back_checkpoint_and_can_resume(self):
        from app.services.pipeline_batches import run_batch
        self.raw()
        self.submit()
        work_once(self.factory)

        def fail(*args):
            run_batch(*args)
            raise RuntimeError('private-id')

        with patch('app.services.jobs.run_batch', side_effect=fail):
            work_once(self.factory)
        self.assertEqual(self.job()['state'], 'failed')
        self.assertNotIn('private-id', str(self.job()))
        with self.factory() as db:
            self.assertEqual(db.query(Stage).count(), 0)
            self.assertEqual(db.query(CleaningDecision).count(), 0)
        self.action('resume')
        self.assertEqual(self.drain()['processed'], 5)

    def test_draft_cancel_and_atomic_publish(self):
        self.stages(20)
        self.submit('knowledge')
        work_once(self.factory)
        work_once(self.factory)
        self.assertEqual(self.job()['metrics']['prepared'], 16)
        with self.factory() as db:
            self.assertEqual(db.query(Chunk).filter_by(chunk_type='labeled').one().content_block, 'old')
        self.action('cancel')
        with self.factory() as db:
            self.assertEqual(db.scalar(select(func.count()).select_from(drafts)), 0)
        self.submit('knowledge')
        result = self.drain()
        self.assertEqual(result['metrics']['published'], 20)
        self.assertTrue(result['lexical_only'])
        with self.factory() as db:
            self.assertEqual(db.query(Chunk).count(), 21)
            self.assertEqual(db.query(Chunk).filter_by(chunk_type='chat').one().content_block, 'chat')
            self.assertEqual(db.scalar(select(func.count()).select_from(drafts)), 0)

    def test_empty_or_changed_sources_never_replace_old_index(self):
        self.stages(0)
        self.submit('knowledge')
        self.assertEqual(self.drain()['error'], 'no_knowledge')
        self.action('cancel')
        self.stages(1)
        self.submit('knowledge')
        work_once(self.factory)
        work_once(self.factory)
        with self.factory.begin() as db:
            db.query(Stage).one().status = 'rejected'
        self.assertEqual(self.drain()['error'], 'sources_changed')
        with self.factory() as db:
            self.assertEqual(db.query(Chunk).filter_by(content_block='old').count(), 2)

    def test_embedding_batch_failure_and_retry(self):
        from requests.exceptions import Timeout
        self.settings.embedding_api_key = 'local'
        self.stages(17)
        self.submit('knowledge')
        with patch.object(get_embedding_service(), 'embed_texts', side_effect=[Timeout(), [[1., 0.]]*16, [[0., 1.]]]) as mock:
            self.assertEqual(self.drain()['error'], 'retrying')
            with self.factory.begin() as db:
                db.get(Job, self.id).available_at = 0
            self.assertEqual(self.drain()['state'], 'completed')
            self.assertEqual([len(c.args[0]) for c in mock.call_args_list], [16, 16, 1])
        with self.factory() as db:
            self.assertEqual(db.query(Chunk).filter(Chunk.embedding.isnot(None)).count(), 17)

    def test_annotation_spending_limit_and_partial_failures(self):
        self.settings.deepseek_api_key = 'local'
        self.stages(6, 'pending')
        self.submit('annotate', limit=4)
        with patch('app.services.quality_scorer.LLMQualityScorer.score', return_value=None) as score:
            self.assertEqual(self.drain()['error'], 'model_failures')
            self.assertEqual(score.call_count, 3)
            self.action('resume')
            report = self.drain()
            self.assertEqual(report['metrics']['failed'], 4)
            self.assertEqual(score.call_count, 4)
        with self.factory() as db:
            self.assertEqual(db.query(Stage).filter(Stage.auto_flags.is_(None)).count(), 2)

    def test_resume_after_last_failure_respects_exact_limit(self):
        self.settings.deepseek_api_key = 'local'
        self.stages(4, 'pending')
        self.submit('annotate', limit=3)
        with patch('app.services.quality_scorer.LLMQualityScorer.score', return_value=None) as score:
            self.assertEqual(self.drain()['state'], 'failed')
            self.action('resume')
            self.assertEqual(self.drain()['processed'], 3)
            self.assertEqual(score.call_count, 3)
