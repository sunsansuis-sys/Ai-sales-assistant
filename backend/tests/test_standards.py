from unittest import TestCase
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.models.database import get_db
from app.models.chat import KnowledgeArticle, KnowledgeChunk
from app.models.standard import Standard, StandardQuestion
from app.routers import knowledge, standards


class StandardTests(TestCase):
    def setUp(self):
        engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread':False})
        self.addCleanup(engine.dispose)
        for model in (KnowledgeArticle, KnowledgeChunk, Standard, StandardQuestion):
            model.__table__.create(engine)
        db = self.enterContext(Session(engine))
        app = FastAPI()
        app.include_router(standards.router)
        app.include_router(knowledge.router)
        app.dependency_overrides[get_db] = lambda: db
        self.client = self.enterContext(TestClient(app))
        self.url = '/api/admin/standards'
        self.body = dict(category='退款流程', title='退款流程是什么？', aliases=['如何办理退款'], answer='打开售后服务入口。')

    def test_publish_edit_withdraw(self):
        row = self.client.post(self.url, json=self.body).json()
        url = self.url + '/' + str(row['id'])
        def ask():
            return self.client.post('/api/knowledge/ask', json={'question':'请问，如何办理退款？','mode':'bm25'}).json()
        self.assertEqual(ask()['sources'], [])
        published = self.client.post(url+'/publish?revision=1').json()
        self.assertEqual(published['revision'], 2)
        self.assertEqual(ask()['answer'], self.body['answer']+' [来源 1]')
        self.assertEqual(self.client.delete(url+'?revision=2').status_code, 409)
        edited = dict(self.body, answer='修改后的流程。')
        self.assertEqual(self.client.put(url+'?revision=1',json=edited).status_code,409)
        self.client.put(url+'?revision=2', json=edited).raise_for_status()
        self.assertEqual(ask()['sources'][0]['preview'],self.body['answer'])
        self.client.post(url+'/publish?revision=3').raise_for_status()
        for path, field in [('retrieve','query'),('ask/stream','question')]:
            result = self.client.post('/api/knowledge/'+path,json={field:self.body['title']})
            self.assertIn('修改后的流程', result.text)
        self.client.post(url+'/withdraw?revision=4').raise_for_status()
        self.assertEqual(ask()['sources'], [])
        self.client.delete(url+'?revision=5').raise_for_status()
        self.assertEqual(self.client.get(self.url).json(), [])

    def test_no_conflicting_questions(self):
        self.assertEqual(self.client.post(self.url,json=dict(self.body,aliases=['退款流程是什么'])).status_code,422)
        for i in (1,2):
            self.client.post(self.url,json=self.body).raise_for_status()
            response=self.client.post(f'{self.url}/{i}/publish?revision=1')
            self.assertEqual(response.status_code,200 if i==1 else 409)
