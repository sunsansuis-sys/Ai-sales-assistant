"""无网络、无业务库的端到端检索评测。向量仅从演示文档拟合，不使用测试问题或标签。"""
import json
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.chat import KnowledgeArticle, KnowledgeChunk
from app.services.lexical import normalize, tokens
from app.services.retrieval_eval import evaluate, read_questions

DATA = Path(__file__).resolve().parents[2] / 'evaluation'


class LocalLSA:
    """对字和词的 TF-IDF 矩阵做截断 SVD，保留 16 个潜在维度。"""
    @staticmethod
    def features(text):
        return Counter([c for c in normalize(text) if '\u3400' <= c <= '\u9fff'] + tokens(text))

    def __init__(self, texts):
        counts = [self.features(t) for t in texts]
        vocab = sorted(set().union(*counts))
        self.vocab = {term: i for i, term in enumerate(vocab)}
        matrix = np.array([[row[t] for t in vocab] for row in counts], dtype=float)
        self.idf = np.log((1 + len(texts)) / (1 + (matrix > 0).sum(axis=0))) + 1
        weighted = np.log1p(matrix) * self.idf
        weighted /= np.linalg.norm(weighted, axis=1, keepdims=True)
        self.basis = np.linalg.svd(weighted, full_matrices=False)[2][:16].T
        # 固定奇异向量的符号，使语料指纹不受线性代数库符号约定影响。
        pivot = np.abs(self.basis).argmax(axis=0)
        self.basis *= np.sign(self.basis[pivot, np.arange(self.basis.shape[1])])

    def embed_text(self, text):
        vector = np.zeros(len(self.vocab))
        for term, tf in self.features(text).items():
            if term in self.vocab:
                vector[self.vocab[term]] = np.log1p(tf)
        projection = (vector * self.idf) @ self.basis
        # 未见过的查询落入与文档正交的维度，不产生伪命中。
        return [*projection.round(10).tolist(), float(not np.linalg.norm(projection))]


@contextmanager
def demo_corpus(docs=None):
    if docs is None:
        docs = json.loads((DATA / 'corpus.json').read_text(encoding='utf-8'))
    texts = [title + '\n' + body for _, title, body in docs]
    embedder = LocalLSA(texts)
    cfg = get_settings().model_copy(update=dict(
        rag_rerank_url='', rag_candidate_limit=40, rag_rrf_k=60, rag_rerank_limit=20,
        rag_article_similarity_threshold=.55, rag_chunk_similarity_threshold=.40))
    engine = create_engine('sqlite://')
    try:
        with Session(engine) as db:
            for cls in (KnowledgeArticle, KnowledgeChunk):
                cls.__table__.create(engine)
            for (key, title, body), text in zip(docs, texts):
                kind, num = key.split(':')
                args = dict(id=int(num), embedding=json.dumps(embedder.embed_text(text)))
                if kind == 'article':
                    db.add(KnowledgeArticle(scene=title, recommended_response=body, is_verified=True, **args))
                else:
                    db.add(KnowledgeChunk(topic_summary=title, content_block=body, chunk_type='chat', **args))
            db.commit()
            yield db, embedder, cfg
    finally:
        engine.dispose()


def run_demo(k=5):
    with demo_corpus() as (db, embedder, cfg):
        questions = read_questions(DATA / 'questions.jsonl')
        return evaluate(db, questions, k, embedder, cfg, 'TF-IDF + LSA (16)', demo=True)
