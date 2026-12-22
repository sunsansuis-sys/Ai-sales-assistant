"""数据库任务队列。每次领取一批，过期可恢复，所有写入都要核对本次租约。"""
import logging
from threading import Event
import time
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from requests.exceptions import HTTPError, Timeout, ConnectionError as NetworkError

from app.services import telemetry as obs
from app.models.job import Job, drafts
from app.services.pipeline_batches import BatchError, run_batch

LEASE_SECONDS = 180
MAX_RETRIES = 3
ACTIVE = ('queued', 'running')
logger = logging.getLogger(__name__)
_wake = Event()


def notify():
    _wake.set()


class LeaseLost(Exception):
    pass


def transition(db, job, state):
    job.state = state
    job.owner = job.requested = None
    job.available_at = 0
    if state in ('completed', 'cancelled'):
        job.slot = None
        if job.kind == 'knowledge':
            db.execute(drafts.delete().where(drafts.c.job_id == job.id))


def control(db, job_id, action):
    # UPDATE 在 SQLite 和 PostgreSQL 上均能串行化状态修改。
    db.execute(update(Job).where(Job.id == job_id).values(updated_at=time.time()))
    job = db.get(Job, job_id, populate_existing=True)
    if not job:
        raise LookupError
    if action == 'resume' and job.state in ('paused', 'failed'):
        transition(db, job, 'queued')
        job.error = None
        job.retries = 0
        job.checkpoint = dict(job.checkpoint, failures=0)
    elif ((action == 'pause' and job.state in ACTIVE and not job.requested)
          or (action == 'cancel' and job.slot and job.requested != 'cancelled')):
        target = 'paused' if action == 'pause' else 'cancelled'
        if job.owner and job.available_at > time.time():
            job.requested = target
        else:
            transition(db, job, target)
    else:
        raise ValueError
    db.commit()
    notify()
    return job


def claim(factory):
    now = time.time()
    with factory() as db:
        ready = (Job.state.in_(ACTIVE), Job.available_at <= now)
        query = select(Job).where(*ready).order_by(Job.updated_at, Job.id).limit(1)
        if db.get_bind().dialect.name == 'postgresql':
            query = query.with_for_update(skip_locked=True)
        item = db.scalar(query)
        if not item:
            return None
        owner = uuid4().hex
        abandoned = bool(item.owner)
        result = db.execute(update(Job).where(*ready, Job.id == item.id, Job.owner == item.owner)
                            .values(owner=owner, state='running', available_at=now + LEASE_SECONDS)
                            .execution_options(synchronize_session=False))
        if not result.rowcount:
            return None
        db.refresh(item)
        if item.requested:
            transition(db, item, item.requested)
        elif abandoned:
            item.retries += 1
            item.error = 'worker_lost'
            if item.retries > MAX_RETRIES:
                transition(db, item, 'failed')
        db.flush()
        db.expunge(item)
        db.commit()
        return item


def lock_job(db, snapshot):
    # 以条件更新代替先读后写，失去租约的旧 worker 即使收到迟到响应也不能提交。
    result = db.execute(update(Job).where(Job.id == snapshot.id, Job.owner == snapshot.owner,
                                         Job.state == 'running')
                        .values(available_at=time.time() + LEASE_SECONDS)
                        .execution_options(synchronize_session=False))
    if not result.rowcount:
        raise LeaseLost
    return db.get(Job, snapshot.id, populate_existing=True)


def execute_batch(db, snapshot):
    done = run_batch(db, snapshot, lambda: lock_job(db, snapshot).requested)
    job = lock_job(db, snapshot)
    job.processed, job.total = snapshot.processed, snapshot.total
    job.metrics, job.checkpoint = snapshot.metrics, snapshot.checkpoint
    job.retries = 0
    job.error = None
    state = job.requested or ('completed' if done else 'running')
    if snapshot.state == 'failed' and not job.requested:
        state, job.error = 'failed', snapshot.error
    transition(db, job, state)
    db.commit()


def record_failure(db, snapshot, exc):
    job = lock_job(db, snapshot)
    job.error = str(exc) if isinstance(exc, BatchError) else 'batch_failed'
    transient = isinstance(exc, (OperationalError, Timeout, NetworkError))
    if isinstance(exc, HTTPError) and exc.response is not None:
        status = exc.response.status_code
        transient = status in (408, 429) or status >= 500
    if job.requested:
        transition(db, job, job.requested)
    elif transient and job.retries < MAX_RETRIES:
        job.retries += 1
        job.owner = None
        job.available_at = time.time() + 2 ** job.retries
        job.error = 'retrying'
        obs.fallback('batch_retry')
    else:
        obs.failure('batch_failed')
        transition(db, job, 'failed')
    db.commit()


def work_once(factory):
    snapshot = claim(factory)
    if snapshot is None:
        return False
    if not snapshot.owner:
        return True
    with factory() as db, obs.batch(snapshot,db.get_bind()):
        try:
            try:
                execute_batch(db, snapshot)
            except LeaseLost:
                raise
            except Exception as exc:
                db.rollback()
                logger.warning('Job %d batch failed (%s)', snapshot.id, type(exc).__name__)
                record_failure(db, snapshot, exc)
        except LeaseLost:
            obs.failure('lease_lost')
            db.rollback()
    return True


def worker_loop(factory, stop, interval):
    delay=interval
    while not stop.is_set():
        try:
            if work_once(factory):
                delay=interval
                continue
        except Exception as exc:
            logger.error('Worker unavailable (%s)', type(exc).__name__)
        if _wake.wait(delay):
            _wake.clear()
            delay=interval
        else:
            delay=min(interval*4,delay*2)
