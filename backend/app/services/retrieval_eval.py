"""对固定知识快照运行四组配对检索实验，不调用回答生成。"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.filter import get_data_filter
from app.services.lexical import BM25, text_fields
from app.services.retrieval import HybridRetriever, SOURCES
from app.services.retrieval_metrics import paired_delta, score, summarize

STRATEGIES = {
    'bm25': ('bm25', False),
    'vector': ('vector', False),
    'hybrid': ('hybrid', False),
    'rerank': ('hybrid', True),
}
DocId = Annotated[str, Field(pattern=r'^(article|chunk):[1-9][0-9]*$')]
Grade = Annotated[int, Field(strict=True, ge=1, le=3)]


class Question(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    id: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,64}$')
    group: str = Field(default='全部问题', min_length=1, max_length=64)
    query: str = Field(min_length=1, max_length=1000)
    previous_question: str | None = Field(None, min_length=1, max_length=1000)
    session_id: str | None = Field(None, min_length=1, max_length=100)
    relevant: dict[DocId, Grade]
    unanswerable: bool = Field(False, strict=True)

    @model_validator(mode='after')
    def check_labels(self):
        if bool(self.relevant) == self.unanswerable:
            raise ValueError('正例必须提供来源，负例需明确标记 unanswerable')
        return self


def _unique(pairs):
    d = dict(pairs)
    if len(d) != len(pairs):
        raise ValueError('JSON 字段重复')
    return d


def read_questions(path: Path):
    questions = []
    with path.open(encoding='utf-8-sig') as stream:
        for i, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                questions.append(Question.model_validate(json.loads(line, object_pairs_hook=_unique)))
            except ValueError:
                raise ValueError(f'评测集第 {i} 行无效，请检查 JSON、字段、来源编号、相关等级和负例标记') from None
    return questions


def _encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def _snapshot(db, questions):
    """流式计算语料指纹并校验金标归属。摘要不含连接字符串、正文或会话 ID。"""
    if not questions or len({q.id for q in questions}) != len(questions):
        raise ValueError('需要至少一个问题，题号必须唯一')
    labels = {key for q in questions for key in q.relevant}
    available = {}
    scopes = {q.session_id for q in questions if q.session_id is not None}
    vector_scopes = set()
    total = vectors = 0
    digest = hashlib.sha256()
    for kind, (model, column) in SOURCES.items():
        for doc in db.query(model).order_by(model.id).yield_per(256):
            scope = getattr(doc, column.key)
            key = f'{kind}:{doc.id}'
            title, body = text_fields(doc)
            if key in labels and body.strip():
                available[key] = scope
            vector = doc.embedding
            if vector is not None:
                vectors += 1
                if scope in scopes:
                    vector_scopes.add(scope)
                if not isinstance(vector, str):
                    vector = vector.tolist()
            digest.update(_encoded([key, scope, title, body, getattr(doc, 'is_verified', None),
                                    getattr(doc, 'source_type', None), getattr(doc, 'chunk_type', None), vector]))
            total += 1
    if not total:
        raise ValueError('知识库为空，无法评测')
    for q in questions:
        for key in q.relevant:
            if key not in available or (q.session_id is not None and available[key] != q.session_id):
                raise ValueError(f'{q.id} 的来源 {key} 不存在、正文为空或不属于指定会话')
    return dict(documents=total, vectors=vectors, corpus_sha256=digest.hexdigest()), vector_scopes


class SharedEmbedding:
    """同一问题仅请求一次向量，避免不同策略得到不同输入。单列向量化耗时。"""
    def __init__(self, embedder):
        self.embedder = embedder
        self.query = None
        self.vector = None
        self.ms = 0.

    def embed_text(self, text):
        if self.query is None:
            self.query = text
            start = perf_counter()
            try:
                self.vector = self.embedder.embed_text(text)
            finally:
                self.ms = (perf_counter() - start) * 1000
        if self.query != text or self.vector is None:
            raise ValueError('查询向量不可用')
        return self.vector


def _run_one(retriever, question, strategy, k, has_vectors):
    mode, use_rerank = STRATEGIES[strategy]
    shared = retriever.embedder
    before = shared.ms
    start = perf_counter()
    docs, trace = retriever.search(question.query, session_id=question.session_id, top_k=k,
                                   mode=mode, use_rerank=use_rerank,
                                   previous_question=question.previous_question)
    ms = (perf_counter() - start) * 1000 - (shared.ms - before)
    ranking = [f"{d['type']}:{d['id']}" for d in docs]
    warnings = list(trace['warnings'])
    if mode != 'bm25' and not has_vectors:
        warnings.append('no_indexed_vectors')
    return dict(ranking=ranking, scores=score(ranking, question.relevant, k),
                retrieval_ms=round(max(0., ms), 3), warnings=warnings,
                reranker=trace['reranker'], bm25_hits=trace['bm25_hits'], vector_hits=trace['vector_hits'],
                eligible=trace['eligible'])


def evaluate(db, questions, k, embedder, settings, model_name, *, demo=False):
    if not 1 <= k <= 20:
        raise ValueError('K 必须在 1 到 20 之间')
    snapshot, vector_scopes = _snapshot(db, questions)
    # 使用本次快照独立预热的索引，避免复用在线缓存或在实验中途 TTL 到期。
    index = BM25(db)
    cases = []
    names = list(STRATEGIES)
    for i, q in enumerate(questions):
        shared = SharedEmbedding(embedder)
        retriever = HybridRetriever(db, shared, settings, index=index)
        has_vectors = snapshot['vectors'] > 0 if q.session_id is None else q.session_id in vector_scopes
        # 轮换先后顺序，减弱首个策略独占 SQL 编译及缓存开销的影响。
        offset = i % len(names)
        runs = {s: _run_one(retriever, q, s, k, has_vectors) for s in names[offset:] + names[:offset]}
        # 报告中始终按固定顺序呈现，执行顺序只影响计时。
        case = dict(id=q.id, group=q.group, relevant=q.relevant, embedding_ms=round(shared.ms, 3),
                    runs={name: runs[name] for name in names})
        if demo:
            case['query'] = get_data_filter().desensitize(q.query)
        cases.append(case)

    def summary(batch):
        return {s: summarize([c['runs'][s] for c in batch]) for s in names}

    groups = {}
    for c in cases:
        groups.setdefault(c['group'], []).append(c)
    pairs = [('bm25', 'vector'), ('bm25', 'hybrid'), ('vector', 'hybrid'),
             ('hybrid', 'rerank'), ('bm25', 'rerank')]
    comparisons = [paired_delta(cases, a, b) for a, b in pairs]
    parameters = {name: getattr(settings, 'rag_' + name) for name in (
        'candidate_limit', 'rrf_k', 'rerank_limit', 'article_similarity_threshold', 'chunk_similarity_threshold')}
    remote = bool(settings.rag_rerank_url)
    return dict(schema_version=1, demo=demo, created_at=datetime.now(timezone.utc).isoformat(),
                k=k, count=len(cases), **snapshot,
                dataset_sha256=hashlib.sha256(_encoded([q.model_dump() for q in questions])).hexdigest(),
                parameters=dict(**parameters, embedding=model_name, database=db.get_bind().dialect.name,
                                reranker=settings.rag_rerank_model if remote else 'local',
                                rerank_min_score=settings.rag_rerank_min_score if remote else None),
                summary=summary(cases), groups={g: summary(batch) for g, batch in groups.items()},
                comparisons=[v for v in comparisons if v], cases=cases)
