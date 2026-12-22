"""RRF 融合后对有限候选做二次排序，保留各阶段的独立分数。"""
from app.services import telemetry as obs
import math
import re

import requests
from app.services.model_network import model_request

from app.services.lexical import tokens, normalize


def product_codes(terms):
    # 同时含数字和拉丁字母的型号，排除常见的尺寸与容量单位。
    return {t for t in terms if t.isascii() and re.search('[a-z]', t) and re.search('[0-9]', t)
            and not re.fullmatch(r'\d+(?:\.\d+)?(?:ml|kg|g|cm|mm|l|h|gb|mb|w)', t)}


def local_score(query, terms, doc):
    """离线精排特征。各子项均在 [0,1] 内，余弦相似度不叠加业务权重。"""
    title = set(tokens(doc['summary']))
    body = set(tokens(doc['text']))
    size = max(1, len(terms))
    coverage = len(terms & (title | body)) / size
    title_overlap = len(terms & title) / size
    phrase = len(query) >= 2 and normalize(query) in normalize(doc['text'])
    trusted = doc['verified'] or doc['source'] == 'labeled'
    return (.32 * coverage + .18 * title_overlap + .20 * max(0, doc['similarity'] or 0)
            + .17 * doc['fusion_norm'] + .08 * phrase + .05 * trusted)


def remote_scores(query, docs, settings):
    """兼容返回 results[{index,relevance_score}] 的重排服务，拒绝部分或乱序错配。"""
    headers = {}
    if settings.rag_rerank_api_key:
        headers['Authorization'] = 'Bearer ' + settings.rag_rerank_api_key
    with obs.model_call('gen_ai.rerank',settings.rag_rerank_model) as capture:
        response = model_request('post',
            settings.rag_rerank_url, headers=headers, timeout=settings.rag_rerank_timeout,
            json=dict(model=settings.rag_rerank_model, query=query,
                      documents=[d['text'][:2000] for d in docs], top_n=len(docs)),
        )
        response.raise_for_status()
        body = response.json()
        capture['usage'] = body.get('usage')
        results = body['results']
        if not isinstance(results, list) or len(results) != len(docs):
            raise ValueError('incomplete reranking')
        scores = {}
        for row in results:
            idx, value = row['index'], row['relevance_score']
            if (type(idx) is not int or not 0 <= idx < len(docs) or idx in scores
                    or type(value) not in (int, float) or not math.isfinite(value)):
                raise ValueError('invalid reranking')
            scores[idx] = value
        return [scores[i] for i in range(len(docs))]


@obs.observed('rag.rerank')
def rerank(query, terms, docs, settings, trace):
    if not docs:
        return docs
    if settings.rag_rerank_url:
        try:
            scores = remote_scores(query, docs, settings)
            trace['reranker'] = 'model'
        except (requests.RequestException, ValueError, KeyError, TypeError, OverflowError):
            trace['warnings'].append('reranker_unavailable')
            scores = None
    else:
        scores = None
    if scores is None:
        scores = [local_score(query, terms, d) for d in docs]
        trace['reranker'] = 'local'
    for doc, score in zip(docs, scores):
        doc['rerank_score'] = round(score, 6)
    if trace['reranker'] == 'model' and settings.rag_rerank_min_score is not None:
        docs = [d for d in docs if d['rerank_score'] >= settings.rag_rerank_min_score]
    return sorted(docs, key=lambda d: -d['rerank_score'])
