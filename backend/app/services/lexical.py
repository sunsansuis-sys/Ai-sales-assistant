"""面向中文客服问答的 BM25 倒排索引。仅缓存词频、文档长度和会话归属。"""
from collections import Counter, defaultdict
import heapq
import json
import math
import re
from threading import RLock
from time import monotonic
import unicodedata
from weakref import WeakKeyDictionary

from sqlalchemy import event
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.chat import KnowledgeArticle as Article, KnowledgeChunk as Chunk


_WORDS = re.compile(r'[a-z0-9]+(?:[-._/][a-z0-9]+)*|[\u3400-\u9fff]+')
_STOP = set('请问 怎么 如何 什么 多少 一下 这个 那个 时候 可以 是否 客户 客服 你好 请帮 帮我 请教 我想 想问 的话 有没有 能不 不能'.split())


def normalize(text):
    return unicodedata.normalize('NFKC', text or '').lower().strip()


def tokens(text):
    """中文相邻双字，英文、数字和 SKU 保留完整词。去掉常见问句和角色噪声。"""
    terms = []
    for word in _WORDS.findall(normalize(text)):
        if word.isascii():
            terms.append(word)
        elif len(word) > 1:
            terms.extend(word[i:i+2] for i in range(len(word)-1) if word[i:i+2] not in _STOP)
    return terms


def json_list(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return value if isinstance(value, list) else []


def text_fields(item):
    """标题优先；正文按实际知识来源组织，兼容历史 JSON 字符串。"""
    if hasattr(item, 'scene'):
        title = ' '.join(filter(None, [item.scene, item.customer_says]))
        body = '\n'.join(filter(None, [item.recommended_response, *map(str, json_list(item.key_points))]))
    else:
        title = item.topic_summary or ''
        body = item.content_block or ''
    return title, body


class BM25:
    def __init__(self, db):
        self.lengths = {}
        self.sessions = {}
        self.postings = defaultdict(list)
        for kind, columns in (
            ('article', (Article.id, Article.source_session_id, Article.scene, Article.customer_says,
                         Article.recommended_response, Article.key_points)),
            ('chunk', (Chunk.id, Chunk.session_id, Chunk.topic_summary, Chunk.content_block)),
        ):
            for row in db.query(*columns).yield_per(500):
                key = (kind, row.id)
                title, body = text_fields(row)
                terms = tokens(title) + tokens(body)
                if not terms:
                    continue
                self.sessions[key] = row[1]
                self.lengths[key] = len(terms)
                for term, freq in Counter(terms).items():
                    self.postings[term].append((key, freq))
        self.avg_len = sum(self.lengths.values()) / max(1, len(self.lengths))
        # Precompute the immutable contribution once per posting, not per request.
        n = len(self.lengths)
        for term,hits in self.postings.items():
            idf = math.log1p((n-len(hits)+.5)/(len(hits)+.5))
            self.postings[term] = [(key, idf*tf*2.5/(tf+1.5*(.25+.75*self.lengths[key]/self.avg_len)))
                                   for key,tf in hits]

    def search(self, terms, limit, session_id):
        from app.services.rerank import product_codes
        codes = product_codes(terms)
        bound = {key for code in codes for key, _ in self.postings.get(code, ())} if codes else None
        scores = defaultdict(float)
        for term in sorted(set(terms)):
            hits = self.postings.get(term)
            if not hits:
                continue
            for key, contribution in hits:
                if bound is not None and key not in bound:
                    continue
                if session_id is not None and self.sessions[key] != session_id:
                    continue
                scores[key] += contribution
        return heapq.nsmallest(limit, scores.items(), key=lambda x: (-x[1], x[0]))


_cache = WeakKeyDictionary()
_lock = RLock()


@event.listens_for(Session, 'before_flush')
def _mark_changes(db, *_):
    if any(isinstance(obj, (Article, Chunk)) for group in (db.new, db.dirty, db.deleted) for obj in group):
        db.info['rag_changed'] = True


@event.listens_for(Session, 'do_orm_execute')
def _mark_bulk(state):
    if (state.is_delete or state.is_update or state.is_insert) and state.bind_mapper is not None:
        if state.bind_mapper.class_ in (Article, Chunk):
            state.session.info['rag_changed'] = True


@event.listens_for(Session, 'after_commit')
def _invalidate(db):
    if not db.in_nested_transaction() and db.info.pop('rag_changed', False):
        with _lock:
            # 唯一失效标记阻止并发中的旧索引覆盖新提交。
            _cache[db.get_bind()] = (monotonic(), None)


@event.listens_for(Session, 'after_rollback')
def _clear_dirty(db):
    if not db.in_nested_transaction():
        db.info.pop('rag_changed', None)


def lexical_index(db):
    bind = db.get_bind()
    ttl = get_settings().rag_index_ttl_seconds
    if not ttl or db.info.get('rag_changed') or db.new or db.dirty or db.deleted:
        return BM25(db)
    with _lock:
        entry = _cache.get(bind)
        if entry and entry[1] is not None and entry[2]==db.info.get('knowledge_epoch') and monotonic() - entry[0] < ttl:
            return entry[1]
    # SQL 操作在锁外，避免与提交事务互相等待。
    index = BM25(db)
    with _lock:
        if _cache.get(bind) is entry:
            _cache[bind] = (monotonic(), index, db.info.get('knowledge_epoch'))
    return index
