"""完全离线。向量和远程精排使用固定夹具，SQL 和 HTTP 路由使用真实实现。"""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from requests.exceptions import Timeout
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.models.chat import Base, KnowledgeArticle as Article, KnowledgeChunk as Chunk, StagingConversation as Stage
from app.models.database import get_db
from app.routers.knowledge import router
from app.services.embedding import get_embedding_service
from app.services.knowledge import KnowledgeBuilder
from app.services.lexical import lexical_index
from app.services.rag import NO_ANSWER, RAGService
from app.services.retrieval import HybridRetriever, fuse


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        Base.metadata.create_all(engine)
        self.db = Session(engine, autoflush=False)
        self.addCleanup(engine.dispose)
        self.addCleanup(self.db.close)
        self.settings = get_settings()
        self.enterContext(patch.multiple(self.settings, deepseek_api_key='', openai_api_key='',
                                         ark_api_key='', embedding_api_key='', rag_rerank_url='',
                                         rag_index_ttl_seconds=60, rag_context_max_chars=6000, rag_rerank_min_score=None,
                                         rag_article_similarity_threshold=.55,
                                         rag_chunk_similarity_threshold=.40))
        self.embed = self.enterContext(patch.object(get_embedding_service(), 'embed_text', return_value=[1, 0]))
        self.search = HybridRetriever(self.db).search

    def chunk(self, content, vector=None, sid='a', title='', **kw):
        obj = Chunk(content_block=content, topic_summary=title, session_id=sid,
                    embedding=json.dumps(vector) if vector is not None else None, **kw)
        self.db.add(obj)
        self.db.commit()
        return obj.id

    def article(self, scene, response, vector=None, sid='a', **kw):
        obj = Article(scene=scene, recommended_response=response, source_session_id=sid,
                      embedding=json.dumps(vector) if vector is not None else None, **kw)
        self.db.add(obj)
        self.db.commit()
        return obj.id

    def test_fusion_is_by_source_and_rank(self):
        a, b, c = ('article', 1), ('chunk', 1), ('chunk', 2)
        fused = fuse([(a, 900), (b, .2)], [(c, 1.), (b, .8)], 60)
        self.assertEqual([key for key, _ in fused], [b, a, c])
        self.assertAlmostEqual(fused[0][1]['rrf_score'], 2 / 62)

    def test_global_top_k_shared_vector_and_dual_recall(self):
        self.article('运费说明', '退换商品邮费说明', [0, 1])
        self.chunk('物流费用由商家承担', [1, 0])
        self.chunk('退货运费谁付？凭运费险报销', [.8, .6], source_ids='[22,23]')
        docs, trace = self.search('退货运费', top_k=2, use_rerank=False)
        self.embed.assert_called_once_with('退货运费')
        self.assertEqual(trace['fused'], 3)
        self.assertEqual(len(docs), 2)
        self.assertEqual(docs[0]['source_ids'], [22, 23])
        self.assertEqual(docs[0]['vector_rank'], 2)
        self.assertEqual(docs[0]['rank'], 1)
        self.assertEqual(trace['reranker'], 'off')

    def test_session_scope_applies_to_articles_and_chunks_before_limit(self):
        self.article('退款申请', '其他客户的说明', [1, 0], sid='b')
        self.chunk('退款申请', [1, 0], sid='b')
        self.article('退款', '本客户的退款申请', [.9, .3])
        self.chunk('退款到账时间', [.8, .4])
        for mode in ('hybrid', 'bm25', 'vector'):
            with self.subTest(mode=mode):
                docs, _ = self.search('退款申请', session_id='a', mode=mode)
                self.assertEqual([d['session_id'] for d in docs], ['a', 'a'])
                self.assertEqual(self.search('退款', session_id='none', mode=mode)[0], [])

    def test_lexical_only_sku_guards_and_embedding_outage(self):
        self.chunk('AX-100 发货时间为七天', [1, 0])
        wanted = self.chunk('AX-10 当天发货')
        docs, _ = self.search('ＡＸ-１０ 什么时候发货', mode='bm25')
        self.assertEqual([x['id'] for x in docs], [wanted])
        self.embed.assert_not_called()
        self.embed.side_effect = RuntimeError('secret')
        docs, trace = self.search('ax-10 发货')
        self.assertEqual(docs[0]['id'], wanted)
        self.assertIsNone(docs[0]['similarity'])
        self.assertEqual(trace['warnings'], ['embedding_unavailable'])
        self.assertEqual(self.search('AX-11 发货')[0], [])

    def test_follow_up_inherits_only_unambiguous_code(self):
        self.chunk('AX-10 退货流程', [1, 0])
        self.chunk('AX-100 退货流程', [1, 0])
        docs, trace = self.search('那退货呢？', previous_question='之前想买 AX-10')
        self.assertEqual(trace['inherited_model'], 'ax-10')
        self.assertEqual([d['id'] for d in docs], [1])
        self.assertNotIn('之前想买', self.embed.call_args.args[0])
        docs, trace = self.search('那 AX-100 呢？', previous_question='AX-10')
        self.assertEqual([d['id'] for d in docs], [2])
        self.assertNotIn('inherited_model', trace)
        docs, trace = self.search('那退货呢？', previous_question='AX-10 和 AX-100')
        self.assertNotIn('inherited_model', trace)

    def test_reranking_can_reverse_fusion_without_a_second_vector_call(self):
        self.article('费用通知', '关于运费的通知，详情请联系客服', [1, 0])
        self.chunk('未拆封可申请运费险', [.95, .1], title='退货运费', chunk_type='labeled')
        raw, _ = self.search('退货运费', use_rerank=False)
        ranked, _ = self.search('退货运费')
        self.assertEqual(raw[0]['type'], 'article')
        self.assertEqual(ranked[0]['type'], 'chunk')
        self.assertEqual(self.embed.call_count, 2)
        self.assertEqual(ranked[0]['fusion_rank'], 2)

    def test_broken_vectors_do_not_pollute_scores(self):
        for v in ([0, 0], [1, 0, 0], [float('nan'), 0], []):
            self.chunk('不合规记录', v)
        self.article('七天退货', '提供无理由退货', [1, 0], is_verified=True, source_type='labeled')
        docs, trace = self.search('退货', mode='vector')
        self.assertEqual([d['similarity'] for d in docs], [1.0])
        self.assertIn('invalid_vectors', trace['warnings'])

    def test_index_reuse_edit_and_bulk_delete(self):
        key = self.chunk('隔日到货')
        index = lexical_index(self.db)
        self.assertIs(lexical_index(self.db), index)
        self.db.get(Chunk, key).content_block = '门店自提'
        self.db.commit()
        self.assertEqual(self.search('隔日', mode='bm25')[0], [])
        self.assertEqual(len(self.search('自提', mode='bm25')[0]), 1)
        self.db.query(Chunk).delete()
        self.db.commit()
        self.assertEqual(self.search('自提', mode='bm25')[0], [])

    def test_offline_rerank_promotes_trusted_title_and_collapses_duplicates(self):
        self.chunk('运输保险规定', [1, 0])
        self.chunk('运输保险规定', [1, 0])
        wanted = self.article('退货运费', '凭保单报销', [.8, .6], is_verified=True)
        raw, _ = self.search('退货运费', mode='vector', use_rerank=False)
        ranked, trace = self.search('退货运费', mode='vector')
        self.assertEqual(raw[0]['type'], 'chunk')
        self.assertEqual((ranked[0]['type'], ranked[0]['id']), ('article', wanted))
        self.assertEqual(len(ranked), 2)
        self.assertEqual(trace['reranker'], 'local')

    @patch('app.services.rerank.requests.post')
    def test_model_rerank_reorders_by_index_and_falls_back_atomically(self, post):
        self.settings.rag_rerank_url = 'https://mock.invalid/rerank'
        self.chunk('退货地址请联系 13800000000', [1, 0])
        self.chunk('收到货后可以退换', [.9, .1])
        response = post.return_value
        response.json.return_value = dict(results=[
            dict(index=1, relevance_score=.91), dict(index=0, relevance_score=.05)])
        docs, trace = self.search('能退吗 13800000000', mode='vector')
        self.assertNotIn('13800000000', str(post.call_args.kwargs['json']))
        self.assertEqual([d['id'] for d in docs], [2, 1])
        self.assertEqual(trace['reranker'], 'model')
        self.settings.rag_rerank_min_score = .95
        self.assertEqual(self.search('退货', mode='vector')[0], [])
        response.json.return_value = dict(results=[dict(index=1, relevance_score=.99)] * 2)
        docs, trace = self.search('退货', mode='vector')
        self.assertEqual(trace['reranker'], 'local')
        self.assertIn('reranker_unavailable', trace['warnings'])
        self.assertNotEqual(docs[0]['rerank_score'], .99)
        post.side_effect = Timeout('private endpoint')
        fallback, trace = self.search('退货', mode='vector')
        self.assertEqual(fallback, docs)
        self.assertIn('reranker_unavailable', trace['warnings'])
        self.assertNotIn('private endpoint', str(trace))

    def test_context_bound_and_no_answer(self):
        self.chunk('退货条件' + '防伪标签' * 200)
        self.chunk('退货条件' + '包装完整' * 200)
        self.settings.rag_context_max_chars = 80
        rag = RAGService(self.db)
        with patch.object(rag, '_generate_answer', return_value='ok') as generate:
            result = rag.answer('退货条件', mode='bm25')
            self.assertEqual(len(result['sources']), 1)
            self.assertTrue(result['sources'][0]['truncated'])
            self.assertLessEqual(len(generate.call_args.args[1]), 80)
            self.assertEqual(rag.answer('无关问题', mode='bm25')['answer'], NO_ANSWER)
            generate.assert_called_once()

    def test_http_preview_stream_question_and_legacy_search(self):
        self.article('多久到货', '次日送达', [.9, .1], is_verified=True)
        self.chunk('包裹多久到货', [1, 0], source_ids=[73])
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = lambda: self.db
        with TestClient(app) as client:
            def post(route, **kw):
                return client.post('/api/knowledge/' + route, json=kw)
            self.assertEqual(post('retrieve', query='  ').status_code, 422)
            self.assertEqual(post('retrieve', query='到货', top_k=0).status_code, 422)
            self.assertEqual(post('ask', question='到货', mode='oops').status_code, 422)
            preview = post('retrieve', query='到货').json()
            standard = post('ask', question='到货').json()
            stream = post('ask/stream', question='按要求改写', original_question='到货').text
            self.assertTrue(stream.endswith('data: [DONE]\n\n'))
            first = json.loads(stream.splitlines()[0][6:])
            self.assertEqual(first['sources'], standard['sources'])
            self.assertEqual([s['type'] for s in preview['sources']], [s['type'] for s in first['sources']])
            self.assertIn('preview', preview['sources'][0])
            self.assertNotIn('preview', first['sources'][0])
            self.assertEqual(post('search', query='到货').json()[0]['session_id'], 'a')

    def test_labeled_build_without_model_and_transactional_rebuild(self):
        self.db.add(Stage(session_id='abc', original_text='原文', cleaned_text='这款产品支持七天退货，申请时请先保留购物凭证。',
                          human_question='人工退货说明', auto_question='自动摘要', status='approved'))
        self.db.commit()
        builder = KnowledgeBuilder(self.db)
        self.assertEqual(builder.build_from_labeled_data()['chunks_created'], 1)
        self.embed.assert_not_called()
        self.assertEqual(self.search('七天退货', mode='bm25')[0][0]['summary'], '人工退货说明')
        self.embed.side_effect = RuntimeError('unavailable')
        with patch.multiple(self.settings, embedding_api_key='fake', embedding_base_url='http://fake', embedding_model='mock'):
            with self.assertRaises(RuntimeError):
                builder.build_from_labeled_data()
        self.db.rollback()
        self.assertEqual(self.db.query(Chunk).count(), 1)
