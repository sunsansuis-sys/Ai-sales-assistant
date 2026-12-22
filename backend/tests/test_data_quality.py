"""Data quality dashboard tests use only a transient local SQLite database."""
from datetime import date
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.deps import get_current_user, get_optional_user
from app.models.chat import RawChat, StagingConversation as Stage, CleaningDecision
from app.models.database import get_db
from app.routers.admin import router
from app.services.admin import MIN_TIMESTAMP
from app.services.data_quality import DAY, ReplayLimit, overview, replay
from app.services.filter import get_data_filter


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread':False})
        for model in (RawChat, Stage, CleaningDecision):
            model.__table__.create(self.engine)
        self.db = Session(self.engine)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

    def message(self, t, outcome=None, sid='PRIVATE', masked=False):
        row = RawChat(session_id=sid, timestamp=t, content='PRIVATE', msg_type=1)
        self.db.add(row)
        self.db.flush()
        if outcome:
            self.db.add(CleaningDecision(raw_id=row.id, outcome=outcome, masked=masked, rule_version='v2'))

    def stage(self, t, status='pending', tier=None, sid='PRIVATE', **kw):
        flags = {'assessment':{'tier':tier, 'model':'PRIVATE'}} if tier else None
        self.db.add(Stage(session_id=sid, start_time=t, status=status, original_text='PRIVATE',
                          auto_flags=flags, **kw))

    def test_cst_boundaries_and_comparison(self):
        start = MIN_TIMESTAMP + DAY * 7
        self.message(MIN_TIMESTAMP-1,'kept')
        self.message(start-1,'kept')
        self.message(start,'duplicate',masked=True)
        self.message(start+1,'media')
        self.message(start+2,'PRIVATE')
        self.message(start+3,'existing')
        self.message(start+4,'rejected')
        self.message(start+5)
        self.message(start+6,'kept',sid='group@chatroom')
        self.message(start+7,'kept',sid='blocked')
        self.message(start+DAY*7,'kept')
        self.stage(start-1,'approved','high')
        self.stage(start,'rejected','review')
        self.stage(start,'pending','failed')
        self.db.commit()
        with patch.object(get_data_filter(),'BLACKLIST_SESSIONS',['blocked']):
            report=overview(self.db,7,date(2025,10,14))
        cur, prior=report['current'],report['previous']
        self.assertEqual(cur['from_ts'],start)
        self.assertEqual(cur['before_ts'],start+DAY*7)
        self.assertEqual(prior['before_ts'],start)
        self.assertEqual(prior['messages']['total'],1)
        self.assertEqual(cur['messages']['total'],6)
        self.assertEqual(cur['messages']['filtered'],1)
        self.assertEqual(cur['messages']['masked'],1)
        self.assertEqual(cur['messages']['outcomes']['other'],1)
        self.assertEqual(cur['rates'],dict(coverage=5/6,assessed=.5,failure=.5,approval=0))
        self.assertEqual(prior['rates']['approval'],1)
        self.assertNotIn('PRIVATE',str(report))

    def test_empty_legacy_and_zero_denominators(self):
        self.assertIsNone(overview(self.db)['current'])
        self.message(MIN_TIMESTAMP)
        self.db.commit()
        report=overview(self.db)
        self.assertIsNone(report['previous'])
        self.assertEqual(report['current']['rates']['coverage'],0)
        self.db.rollback()
        CleaningDecision.__table__.drop(self.engine)
        current=overview(self.db,0)['current']
        self.assertFalse(current['messages']['available'])
        self.assertEqual(current['messages']['total'],1)
        self.assertTrue(all(v is None for v in current['rates'].values()))

    def test_replay_independent_of_stored_stages_and_no_writes(self):
        t=MIN_TIMESTAMP
        for offset, text, sender in [(0,'多少钱',False),(1,'多少钱',False),
                                     (90,'价格100元，电话13800000000',True),(91,'谢谢',True)]:
            self.db.add(RawChat(session_id='PRIVATE', timestamp=t+offset, content=text,
                                msg_type=1, is_sender=sender))
        self.stage(t,'approved')
        self.db.commit()
        short=replay(self.db,t,t+DAY,60)
        long=replay(self.db,t,t+DAY,300)
        self.assertEqual(short['blocks'],2)
        self.assertEqual(short['paired'],0)
        self.assertEqual(long['blocks'],1)
        self.assertEqual(long['paired'],1)
        self.assertEqual(long['outcomes']['duplicate'],1)
        self.assertEqual(long['masked'],1)
        self.assertEqual(sum(long['outcomes'].values()),4)
        self.assertNotIn('PRIVATE',str(long))
        self.assertNotIn('13800000000',str(long))
        self.assertFalse(self.db.new or self.db.dirty or self.db.deleted)
        self.assertEqual(self.db.query(CleaningDecision).count(),0)
        self.assertEqual(self.db.query(Stage).one().status,'approved')
        for limit in ('MAX_CHARACTERS','MAX_MESSAGES'):
            with patch('app.services.data_quality.'+limit,1),self.assertRaises(ReplayLimit):
                replay(self.db,t,t+DAY,300)

    def test_auth_and_drilldown(self):
        t=MIN_TIMESTAMP+30*DAY
        self.stage(t,'approved','exclude',human_question='改',human_answer=' ',human_category='qa',auto_category='price')
        self.stage(t,'pending','review')
        self.stage(t,'pending','exclude')
        self.stage(t,'pending','failed')
        self.stage(t,'pending')
        self.stage(t,'pending','legacy')
        self.stage(t,'pending','high')
        self.stage(t,'rejected','failed',human_answer='改')
        self.stage(t,'pending',sid='PRIVATE@chatroom')
        self.stage(t-DAY*7)
        self.db.commit()
        app=FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db]=lambda: self.db
        url='/api/admin/quality'
        staging='/api/admin/staging/list'
        params=dict(issue='failed',from_ts=t,before_ts=t+DAY,status='all')
        with TestClient(app) as client:
            trial=dict(from_ts=t,before_ts=t+DAY)
            for path,query in [(url,{}),(staging,params),(url+'/replay',trial)]:
                self.assertEqual(client.get(path,params=query).status_code,401)
            user=SimpleNamespace(role='user')
            for dep in (get_current_user,get_optional_user):
                app.dependency_overrides[dep]=lambda: user
            self.assertEqual(client.get(url).status_code,403)
            self.assertEqual(client.get(staging,params=params).status_code,403)
            user.role='admin'
            self.assertEqual(client.get(url+'/replay',params=trial).json()['total'],0)
            self.assertEqual(client.get(url+'/replay',params=dict(trial,before_ts=t)).status_code,422)
            response=client.get(url)
            self.assertEqual(response.status_code,200)
            self.assertNotIn('PRIVATE',response.text)
            current=response.json()['current']
            counts=current['stages']
            self.assertEqual(counts['total'],8)
            self.assertEqual(counts['unknown_tier'],1)
            self.assertEqual(counts['issues'],dict(approved_conflict=1,partial_edit=1,failed=1,
                                                  needs_review=2,unscored=1,reclassified=1))
            for issue,count in counts['issues'].items():
                args=dict(status='all',issue=issue,from_ts=current['from_ts'],
                          before_ts=current['before_ts'],page_size=1)
                results=client.get(staging,params=args).json()
                self.assertEqual(results['total'],count,issue)
                self.assertEqual(len(results['items']),1)
            self.assertEqual(client.get(url,params=dict(days=8)).status_code,422)
            self.assertEqual(client.get(url,params=dict(end='2025-09-30')).status_code,422)
            self.assertEqual(client.get(staging,params=dict(params,before_ts=t)).status_code,422)
            self.assertEqual(client.get(staging,params=dict(issue='failed')).status_code,422)
            self.assertEqual(client.get(staging,params=dict(status='all')).json()['total'],9)
