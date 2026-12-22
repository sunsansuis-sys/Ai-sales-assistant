"""Cache retrieved evidence, never the generated response. All access follows policy checks."""
from collections import OrderedDict
from functools import lru_cache
from hashlib import sha256
import hmac
import json
import os
import re
from threading import Lock
from time import monotonic, perf_counter

import numpy as np
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import text

from app.releases import manifest
from app.services import governance, telemetry as obs
from app.services.capacity import count


class Store:
    def __init__(self, cfg, redis=None):
        self.cfg = cfg
        self.local = OrderedDict()
        self.mutex = Lock()
        self.stripes = [Lock() for _ in range(128)]
        self.secret = hmac.digest(cfg.jwt_secret_key.encode(), b'rag-evidence-v1','sha256')
        self.cipher = AESGCM(self.secret)
        self.remote = redis
        self.retry = 0
        if cfg.redis_url and redis is None:
            from redis import Redis
            self.remote = Redis.from_url(cfg.redis_url,socket_connect_timeout=.15,
                                         socket_timeout=.15,max_connections=16,retry_on_timeout=False)

    def key(self, parts):
        return 'rag:1:'+hmac.new(self.secret,json.dumps(parts,sort_keys=True).encode(),sha256).hexdigest()

    def keep(self,key,value,seconds):
        with self.mutex:
            self.local[key] = (monotonic()+seconds,value)
            self.local.move_to_end(key)
            if len(self.local)>self.cfg.rag_cache_entries:
                self.local.popitem(last=False)

    def get(self,key):
        with self.mutex:
            row = self.local.get(key)
            if row and row[0]>monotonic():
                self.local.move_to_end(key)
                return json.loads(row[1]), 'l1'
            self.local.pop(key,None)
        if self.remote is not None and self.retry<=monotonic():
            try:
                with self.remote.pipeline() as pipe:
                    data,ttl = pipe.get(key).pttl(key).execute()
                if data and ttl>0:
                    raw=self.cipher.decrypt(data[:12],data[12:],key.encode())
                    self.keep(key,raw,min(self.cfg.rag_cache_ttl,ttl/1000))
                    return json.loads(raw), 'redis'
            except Exception:
                self.retry = monotonic()+5
                count('redis_error')
                obs.fallback('cache_unavailable')
        return None, 'miss'

    def put(self,key,value):
        raw=json.dumps(value,allow_nan=False,ensure_ascii=False).encode()
        if len(raw)>256*1024:
            return
        self.keep(key,raw,self.cfg.rag_cache_ttl)
        if self.remote is not None and self.retry<=monotonic():
            try:
                nonce=os.urandom(12)
                self.remote.setex(key,self.cfg.rag_cache_ttl,nonce+self.cipher.encrypt(nonce,raw,key.encode()))
            except Exception:
                self.retry=monotonic()+5
                count('redis_error')
                obs.fallback('cache_unavailable')


@lru_cache(maxsize=1)
def store():
    from app.config import get_settings
    return Store(get_settings())


def semantic_family(query):
    # Synonyms only. Every other character, including negatives, SKU, dates and amounts, must match.
    return re.sub('多少钱|价格是多少|售价是多少','{price}',query.strip().rstrip('？?'))


def similar(a,b,threshold):
    x,y=np.asarray(a,dtype=float),np.asarray(b,dtype=float)
    return (x.ndim==1 and x.shape==y.shape and bool(x.size)
            and np.isfinite(x).all() and np.isfinite(y).all()
            and 0 < np.linalg.norm(x)*np.linalg.norm(y)
            and float(x@y)>=threshold*np.linalg.norm(x)*np.linalg.norm(y))


def search(service,query,session_id,top_k,mode,use_rerank,previous_question,history):
    db,cfg=service.db,service.settings
    args=(query,session_id,top_k,mode,use_rerank,previous_question,history)
    ctx=governance.state.get()
    if (not ctx or not ctx.get('actor') or not cfg.rag_cache_ttl or service.index is not None
            or db.new or db.dirty or db.deleted or db.info.get('rag_changed')):
        return service.uncached(*args)
    start=perf_counter()
    epoch=db.scalar(text('SELECT generation FROM knowledge_epoch WHERE id=1'))
    if not epoch:
        return service.uncached(*args)
    db.info['knowledge_epoch']=epoch
    cache=store()
    base=('verified-scene-v1',ctx['actor'],ctx['role'],session_id,epoch,manifest(cfg)['fingerprint'],top_k,mode,
          use_rerank,previous_question,history,cfg.rag_rerank_url,cfg.embedding_base_url,
          cfg.ark_base_url,cfg.rag_rerank_min_score,cfg.rag_semantic_similarity)
    key=cache.key((base,query))
    with cache.stripes[int(key[-4:],16)%len(cache.stripes)]:
        hit,level=cache.get(key)
        vector=family=None
        if not hit and mode=='vector' and not (history or previous_question or use_rerank):
            from app.services.query_context import rewrite
            try:
                vector=service.embedder.embed_text(rewrite(query)[0])
            except Exception:
                return service.uncached(*args,prepared=[])
            family=cache.key(('semantic',base,semantic_family(query)))
            neighbor,_=cache.get(family)
            if neighbor and similar(vector,neighbor['vector'],cfg.rag_semantic_similarity):
                hit,level=neighbor,'semantic'
        if hit:
            count('cache_'+level)
            with obs.stage('rag.cache',level=level):
                trace=dict(hit['trace'],cache=level,elapsed_ms=round((perf_counter()-start)*1000,2))
                if level=='semantic':
                    from app.services.query_context import rewrite
                    trace.pop('rewrite_terms',None)
                    trace.update(rewrite(query)[1])
                return hit['docs'],trace
        count('cache_miss')
        docs,trace=service.uncached(*args,prepared=vector)
        trace['cache']='miss'
        trace['elapsed_ms']=round((perf_counter()-start)*1000,2)
        if docs and not trace.get('warnings'):
            value=dict(docs=docs,trace=trace)
            try:
                cache.put(key,value)
                if family:
                    cache.put(family,dict(value,vector=list(map(float,vector))))
            except (TypeError,ValueError):
                count('uncacheable')
        return docs,trace


def close():
    if store.cache_info().currsize:
        remote=store().remote
        if remote is not None:
            remote.close()
        store.cache_clear()
