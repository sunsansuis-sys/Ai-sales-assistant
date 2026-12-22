"""每次执行一个有界批次。业务写入与持久化检查点由 worker 统一提交。"""
from collections import Counter
from itertools import groupby
import json

import numpy as np
from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import load_only

from app.config import get_settings
from app.models.chat import KnowledgeChunk as Chunk, RawChat, StagingConversation as Stage, uses_pgvector
from app.models.job import CHUNK_FIELDS, drafts
from app.services.admin import AdminService, pending_messages
from app.services.annotation import annotate, eligible
from app.services.cleaning import fingerprint
from app.services.embedding import get_embedding_service
from app.services.knowledge import KnowledgeBuilder
from app.services.quality_scorer import LLMQualityScorer, model_config, PROMPT_VERSION


class BatchError(Exception):
    """只传固定错误码，禁止将第三方响应或 SQL 内容写入任务。"""


def configuration(kind):
    cfg = get_settings()
    if kind == 'annotate':
        model, url, key = model_config()
        if not key:
            raise BatchError('missing_model')
        return fingerprint([model, url, PROMPT_VERSION])
    if kind == 'knowledge':
        if not get_embedding_service().configured:
            return 'lexical'
        return fingerprint([cfg.embedding_model or cfg.ark_embedding_model,
                            cfg.embedding_base_url or cfg.ark_base_url])
    return 'clean'


def candidates(db, kind):
    if kind == 'clean':
        return pending_messages(db)
    if kind == 'annotate':
        tier = Stage.auto_flags['assessment']['tier'].as_string()
        return eligible(db).filter(tier.is_(None))
    return db.query(Stage).filter(Stage.status == 'approved')


def initialize(db, job):
    model = RawChat if job.kind == 'clean' else Stage
    high = db.query(func.max(model.id)).scalar() or 0
    query = candidates(db, job.kind).filter(model.id <= high).with_entities(model.id)
    if job.kind == 'annotate':
        query = query.limit(job.options['limit'])
    job.total = query.count()
    job.checkpoint = dict(high=high, last=0)
    # 空知识集不能覆盖已上线的知识库。
    if job.kind == 'knowledge' and not job.total:
        raise BatchError('no_knowledge')
    return not job.total


def clean_page(db, job, fence):
    cursor = job.checkpoint
    q = pending_messages(db).filter(RawChat.id <= cursor['high']).options(load_only(
        RawChat.id, RawChat.session_id, RawChat.timestamp, RawChat.content, RawChat.msg_type,
        RawChat.is_sender, RawChat.status, RawChat.reviewed_at, RawChat.reviewed_by, RawChat.auto_flags))
    if 'session' in cursor:
        q = q.filter(tuple_(RawChat.session_id, RawChat.timestamp, RawChat.id) >
                     (cursor['session'], cursor['time'], cursor['last']))
    size = job.options['batch_size']
    page = q.order_by(RawChat.session_id, RawChat.timestamp, RawChat.id).limit(size).all()
    if not page:
        return True
    fence()
    metrics = Counter(job.metrics)
    service = AdminService()
    for sid, rows in groupby(page, key=lambda r: r.session_id):
        metrics['created'] += service.stage_messages(
            db, sid, list(rows), job.options['window_seconds'], metrics)
    job.metrics = dict(metrics)
    last = page[-1]
    job.checkpoint = dict(cursor, session=last.session_id, time=last.timestamp, last=last.id)
    job.processed += len(page)
    return len(page) < size


def annotate_one(db, job, fence):
    # 最后一条触发熔断后再点继续，也不能多处理一条。
    if job.processed >= job.total:
        return True
    cursor = job.checkpoint
    row = candidates(db, job.kind).with_entities(Stage.id).filter(
        Stage.id > cursor['last'], Stage.id <= cursor['high']).order_by(Stage.id).first()
    if not row:
        return True
    result = annotate(db, row.id, LLMQualityScorer(), commit=False, guard=fence)
    usage = result['usage']
    metrics = Counter(job.metrics)
    metrics[result['state']] += 1
    for field in ('attempts', 'prompt_tokens', 'completion_tokens'):
        metrics[field] += usage[field]
    if usage['incomplete'] or usage['estimated_cost'] is None:
        metrics['unknown_cost'] += 1
    else:
        metrics['estimated_cost'] = round(metrics['estimated_cost'] + usage['estimated_cost'], 8)
    job.metrics = dict(metrics)
    failures = cursor.get('failures', 0) + 1 if result['state'] == 'failed' else 0
    job.checkpoint = dict(cursor, last=row.id, failures=failures)
    job.processed += 1
    if result.get('error') in ('provider', 'not_configured') or failures >= 3:
        # 已标记失败的样本保留在人工重试队列，避免循环扣费。
        job.state, job.error = 'failed', 'model_failures'
    return job.processed >= job.total


def _digest(previous, row):
    return fingerprint([previous, row.id, row.session_id, row.cleaned_text or row.original_text,
                        row.source_message_ids, row.start_time, row.end_time, row.human_question or row.auto_question])


def _publish(db, job, fence):
    if fence():
        return False
    if not job.metrics.get('prepared'):
        raise BatchError('no_knowledge')
    # 验证所有已审核来源，避免后台向量化期间撤销的内容重新上线。
    digest = ''
    query = candidates(db, job.kind).order_by(Stage.id).with_for_update().yield_per(256)
    for row in query:
        digest = _digest(digest, row)
    if digest != job.checkpoint.get('digest'):
        raise BatchError('sources_changed')
    count = db.scalar(select(func.count()).select_from(drafts).where(drafts.c.job_id == job.id))
    if count != job.metrics['prepared']:
        raise BatchError('draft_missing')
    deleted = db.query(Chunk).filter(Chunk.chunk_type == 'labeled').delete(synchronize_session=False)
    source = select(*(drafts.c[name] for name in CHUNK_FIELDS)).where(
        drafts.c.job_id == job.id).order_by(drafts.c.stage_id)
    db.execute(Chunk.__table__.insert().from_select(CHUNK_FIELDS, source))
    job.metrics = dict(job.metrics, published=count, replaced=deleted)
    return True


def knowledge_page(db, job, fence):
    cursor = job.checkpoint
    page = candidates(db, job.kind).filter(
        Stage.id > cursor['last'], Stage.id <= cursor['high']).order_by(Stage.id).limit(16).all()
    if not page:
        return _publish(db, job, fence)
    builder = KnowledgeBuilder(db)
    records = []
    digest = cursor.get('digest', '')
    for row in page:
        digest = _digest(digest, row)
        chunk = builder._create_chunk_from_staging(row, embed=False)
        if chunk:
            records.append(dict(job_id=job.id, stage_id=row.id,
                                **{name: getattr(chunk, name) for name in CHUNK_FIELDS}))
    last = page[-1].id
    # 不在慢速网络调用期间占用数据库连接。
    db.rollback()
    if records and job.options['config'] != 'lexical':
        vectors = builder.embedding_service.embed_texts([r['content_block'] for r in records])
        if len(vectors) != len(records):
            raise BatchError('invalid_embedding')
        for record, raw in zip(records, vectors):
            vector = np.asarray(raw, dtype=float)
            if (vector.ndim != 1 or not np.isfinite(vector).all() or not np.any(vector)
                    or len(vector) != cursor.setdefault('dimension', len(vector))):
                raise BatchError('invalid_embedding')
            record['embedding'] = vector.tolist() if uses_pgvector(db) else json.dumps(vector.tolist())
    fence()
    if records:
        db.execute(drafts.insert(), records)
    job.checkpoint = dict(cursor, digest=digest, last=last)
    job.processed += len(page)
    metrics = Counter(job.metrics)
    metrics['prepared'] += len(records)
    metrics['skipped'] += len(page) - len(records)
    job.metrics = dict(metrics)
    return False


def run_batch(db, job, fence):
    if job.options['config'] != configuration(job.kind):
        raise BatchError('config_changed')
    if job.total is None:
        return initialize(db, job)
    handlers = dict(clean=clean_page, annotate=annotate_one, knowledge=knowledge_page)
    return handlers[job.kind](db, job, fence)
