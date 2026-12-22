"""同一问题只向量化一次，分别在两个知识来源检索，再按全局名次融合。"""
from app.services import telemetry as obs
import heapq
import json
import math
import re
from time import perf_counter

import numpy as np
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import defer

from app.config import get_settings
from app.services import governance as policy
from app.models.chat import KnowledgeArticle as Article, KnowledgeChunk as Chunk, uses_pgvector
from app.services.embedding import get_embedding_service
from app.services.filter import get_data_filter
from app.services.query_context import rewrite
from app.services.lexical import json_list, lexical_index, normalize, text_fields, tokens
from app.services.rerank import product_codes, rerank

SOURCES = {'article': (Article, Article.source_session_id), 'chunk': (Chunk, Chunk.session_id)}


def _unit_vector(raw):
    if isinstance(raw, str):
        raw = json.loads(raw)
    vec = np.asarray(raw, dtype=np.float64)
    if vec.ndim != 1 or not vec.size or not np.isfinite(vec).all():
        raise ValueError('invalid embedding')
    norm = np.linalg.norm(vec)
    if not math.isfinite(norm) or norm == 0:
        raise ValueError('invalid norm')
    return vec / norm


def _scoped(query, column, session_id):
    return query if session_id is None else query.filter(column == session_id)


def vector_hits(db, kind, vector, session_id, limit, threshold, warnings):
    model, scope = SOURCES[kind]
    if uses_pgvector(db):
        distance = model.embedding.cosine_distance(vector.tolist())
        q = db.query(model.id, distance).filter(model.embedding.isnot(None))
        cfg = get_settings()
        if cfg.pg_ann_enabled and session_id is None:
            db.execute(text(f'SET LOCAL hnsw.ef_search = {max(cfg.pg_ef_search,limit)}'))
            rows = q.order_by(distance).limit(limit)
        else:
            # Preserve exact scoped recall even when an approximate index exists.
            rows = _scoped(q, scope, session_id).order_by(distance + 0., model.id).limit(limit)
        for doc_id, dist in rows:
            if dist is not None and math.isfinite(dist) and 1 - dist >= threshold:
                yield (kind, doc_id), min(1., 1 - dist)
        return

    # SQLite 逐批读向量，堆只保存有限个候选。坏向量不破坏整次召回。
    q = db.query(model.id, model.embedding).filter(model.embedding.isnot(None))
    for doc_id, raw in _scoped(q, scope, session_id).yield_per(500):
        try:
            score = float(vector @ _unit_vector(raw))
        except (TypeError, ValueError, OverflowError):
            if 'invalid_vectors' not in warnings:
                warnings.append('invalid_vectors')
            continue
        if score >= threshold:
            yield (kind, doc_id), min(1., score)


@obs.observed('rag.dense')
def dense_search(db, embedding, session_id, limit, thresholds, warnings):
    vec = _unit_vector(embedding)
    hits = []
    for kind, threshold in thresholds.items():
        try:
            # 隔离 pgvector 维度不符等 SQL 失败，仍允许关键词检索使用当前会话。
            with db.begin_nested():
                candidates = vector_hits(db, kind, vec, session_id, limit, threshold, warnings)
                hits.extend(heapq.nsmallest(limit, candidates, key=lambda x: (-x[1], x[0])))
        except SQLAlchemyError:
            warnings.append(kind + '_vector_unavailable')
    return sorted(hits, key=lambda x: (-x[1], x[0]))[:limit]


@obs.observed('rag.documents')
def load_documents(db, keys, session_id):
    """取候选正文时再次限制会话，避免索引更新窗口内使用其他客户的资料。"""
    documents = {}
    mask = get_data_filter().desensitize
    for kind, (model, scope) in SOURCES.items():
        ids = [doc_id for source, doc_id in keys if source == kind]
        if not ids:
            continue
        query = db.query(model).options(defer(model.embedding)).filter(model.id.in_(ids))
        for row in _scoped(query, scope, session_id):
            title, body = text_fields(row)
            if not body.strip():
                continue
            article = kind == 'article'
            summary = mask(title) if title else mask(body)[:120]
            prefix = title + '\n' if title and not body.startswith(title) else ''
            # Only separate a purely procedural return instruction. Free-form
            # address fields, including a value on the next line, stay masked.
            if prefix.endswith('地址\n') and re.fullmatch(
                    r'(?:请|先|在|到|进入|打开|后|通过|提交|审核|申请|退货|售后|页面|订单|详情|中心|系统|'
                    r'可|会|将|显示|查看|获取|确认|仓库|寄回|寄送|收货|地址|和|要求|[，,。 ]){2,60}', body
            ) and re.search('显示|查看|获取', body) and '地址' in body:
                prefix = title + '。\n'
            text = policy.mask(mask(prefix + body))
            summary = policy.mask(summary)
            if not text:
                continue
            header_chars = 0
            if prefix:
                header_chars = text.find('\n') + 1 if '\n' in text else len(text)
            documents[kind, row.id] = dict(
                type=kind, id=row.id, summary=summary[:240], text=text,
                header_chars=header_chars,
                verified_scene=policy.mask(mask(row.scene or '')) if article and row.is_verified else '',
                source=row.source_type if article else row.chunk_type or 'chat',
                session_id=row.source_session_id if article else row.session_id,
                verified=bool(article and row.is_verified),
                source_ids=[] if article else json_list(row.source_ids),
            )
            if not article and row.chunk_type in ('media_image','media_voice') and isinstance(row.entities,dict):
                documents[kind,row.id]['media'] = {k:row.entities[k] for k in (
                    'modality','asset_id','revision','segment','box','start','end','whole') if k in row.entities}
    return documents


@obs.observed('rag.rrf')
def fuse(lexical, dense, k):
    """同一来源与主键合并。两种原始分数量纲不同，RRF 只使用名次。"""
    pool = {}
    for channel, hits in [('bm25', lexical), ('vector', dense)]:
        for rank, (key, score) in enumerate(hits, 1):
            entry = pool.setdefault(key, dict(rrf_score=0., bm25_rank=None, vector_rank=None,
                                              bm25_score=None, similarity=None, rerank_score=None))
            entry[channel + '_rank'] = rank
            entry['bm25_score' if channel == 'bm25' else 'similarity'] = round(score, 6)
            entry['rrf_score'] += 1. / (k + rank)
    return sorted(pool.items(), key=lambda x: (-x[1]['rrf_score'], x[0]))


class HybridRetriever:
    def __init__(self, db, embedder=None, settings=None, index=None):
        self.db = db
        self.embedder = embedder or get_embedding_service()
        self.settings = settings or get_settings()
        self.index = index

    @obs.observed('rag.retrieve')
    def search(self, query, session_id=None, top_k=5, mode='hybrid', use_rerank=True, previous_question=None, history=None):
        from app.services import rag_cache
        return rag_cache.search(self,query,session_id,top_k,mode,use_rerank,previous_question,history)

    def uncached(self,query,session_id,top_k,mode,use_rerank,previous_question,history,prepared=None):
        start = perf_counter()
        if mode not in ('hybrid', 'bm25', 'vector') or not 1 <= top_k <= 20:
            raise ValueError('invalid retrieval options')
        cfg = self.settings
        with obs.stage('rag.rewrite'):
            query, rewrite_info = rewrite(query, history, previous_question)
        if rewrite_info.get('ambiguous_model'):
            return [], dict(mode=mode, bm25_hits=0, vector_hits=0, fused=0, eligible=0, returned=0,
                            reranker='off', reranked=0, warnings=[], elapsed_ms=0, **rewrite_info)
        terms = set(tokens(query))
        warnings = []
        limit = max(top_k, cfg.rag_candidate_limit)
        lexical, dense = [], []
        index = None
        if mode != 'vector' and terms:
            with obs.stage('rag.bm25'):
                index = self.index if self.index is not None else lexical_index(self.db)
                lexical = index.search(terms, limit, session_id)
        if mode != 'bm25' and query:
            try:
                vector = prepared if prepared is not None else self.embedder.embed_text(query)
                thresholds = dict(article=cfg.rag_article_similarity_threshold,
                                  chunk=cfg.rag_chunk_similarity_threshold)
                dense = dense_search(self.db, vector, session_id, limit, thresholds, warnings)
            except Exception:
                # 第三方异常可能含凭证或请求正文，仅返回可操作的降级标记。
                warnings.append('embedding_unavailable')

        ranked = fuse(lexical, dense, cfg.rag_rrf_k)
        codes = product_codes(terms)
        keys = [key for key,_ in ranked]
        # Preserve fusion ranks and recheck the actual text. Only prune using the same epoch.
        if codes and self.db.info.get('knowledge_epoch') and index is not None and self.index is None:
            matched = {key for code in codes for key,_ in index.postings.get(code,())}
            keys = [key for key in keys if key in matched]
        docs = load_documents(self.db, keys, session_id)
        trace = dict(mode=mode, bm25_hits=len(lexical), vector_hits=len(dense),
                     fused=len(ranked), reranker='off', warnings=warnings)
        trace.update(rewrite_info)
        candidates, seen = [], set()
        for rank, (key, features) in enumerate(ranked, 1):
            doc = docs.get(key)
            if not doc:
                continue
            if policy.injection(doc['text']):
                policy.note('source_blocked')
                if 'unsafe_source' not in warnings:
                    warnings.append('unsafe_source')
                continue
            # 型号是硬约束，不能用其他型号的相似话术回答。例如 AX-10 与 AX-100。
            if codes and not codes.intersection(tokens(doc['text'])):
                continue
            # 相同证据只计一次，先折叠再截取精排候选，避免重复条目耗尽窗口。
            identity = ((doc.get('media') or {}).get('modality','text'),normalize(doc['text']))
            if identity in seen:
                continue
            seen.add(identity)
            doc.update(features, fusion_rank=rank,
                       fusion_norm=features['rrf_score'] * (cfg.rag_rrf_k + 1) / 2)
            candidates.append(doc)
        trace['eligible'] = len(candidates)
        trace['reranked'] = 0
        if use_rerank:
            count = max(top_k, cfg.rag_rerank_limit)
            trace['reranked'] = min(count, len(candidates))
            candidates = rerank(query, terms, candidates[:count], cfg, trace)
        results = candidates[:top_k]
        for rank, doc in enumerate(results, 1):
            doc['rank'] = rank
            doc['rrf_score'] = round(doc['rrf_score'], 8)
        trace.update(returned=len(results), elapsed_ms=round((perf_counter() - start) * 1000, 2))
        for warning in trace['warnings']:
            obs.fallback(warning)
        return results, trace
