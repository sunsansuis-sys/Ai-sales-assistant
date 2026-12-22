"""Only explicitly approved non-secret configuration is persisted."""
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import text

ROOT = Path(__file__).parent / 'profiles'
FIELDS = ('model_proxy_mode','pg_ann_enabled','pg_ef_search','model_concurrency','model_qps','model_burst',
          'rag_parallelism','rag_cache_ttl','rag_semantic_similarity','job_workers','mcp_pool_size',
          'deepseek_model','ark_embedding_model','embedding_model','rag_rerank_model',
          'media_qwen_ocr','media_qwen_asr','media_qwen_vision','media_reason_model',
          'rag_qwen_model','rag_openai_model','rag_local_adapter','rag_candidate_limit',
          'rag_rerank_limit','rag_context_max_chars','rag_llm_max_tokens','rag_rrf_k',
          'rag_article_similarity_threshold','rag_chunk_similarity_threshold','mcp_enabled',
          'mcp_timeout_seconds','job_worker_enabled','media_reason_enabled','observability_enabled')


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',',':'))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def load(profile):
    if profile not in ('v1','v2'):
        raise ValueError('Unknown release profile')
    data = json.loads((ROOT / (profile+'.json')).read_text(encoding='utf-8'))
    if set(data) != {'prompt','defaults'} or set(data['defaults']) - set(FIELDS):
        raise ValueError('Invalid release manifest')
    if not isinstance(data['prompt'],str) or not data['prompt'].strip():
        raise ValueError('Invalid RAG prompt')
    return data


def manifest(settings):
    from app.services.sales_tools import INSTRUCTION
    from app.migrate import STEPS
    data = dict(profile=settings.release_profile, build=settings.build_version, environment=settings.app_env,
                schema=STEPS[-1][0], config={k:getattr(settings,k) for k in FIELDS},
                prompts={'rag':digest(settings.rag_prompt),'calculator':digest(INSTRUCTION)})
    return dict(**data, fingerprint=digest(encode(data)))


def record(engine, settings):
    value = manifest(settings)
    with engine.begin() as conn:
        conn.execute(text('INSERT INTO deployment_history(id,fingerprint,manifest) VALUES (:id,:fp,:value)'),
                     dict(id=uuid4().hex,fp=value['fingerprint'],value=encode(value)))
    return value


def history(engine):
    with engine.connect() as conn:
        rows = conn.execute(text('SELECT started_at,manifest FROM deployment_history ORDER BY started_at DESC LIMIT 30'))
        return [dict(started_at=at, **json.loads(data)) for at,data in rows]
