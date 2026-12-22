"""管理员任务中心。仅返回运营指标，不暴露会话游标、租约或密钥。"""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.deps import require_admin
from app.models.database import get_db
from app.models.job import Job
from app.services import telemetry as obs
from app.services.jobs import control, notify
from app.services.pipeline_batches import BatchError, configuration

router = APIRouter(prefix='/api/admin/jobs', tags=['Jobs'], dependencies=[Depends(require_admin)])


class Request(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Clean(Request):
    kind: Literal['clean']
    window_seconds: int = Field(300, ge=1, le=86400)
    batch_size: int = Field(500, ge=1, le=2000)


class Annotate(Request):
    kind: Literal['annotate']
    limit: int = Field(ge=1, le=10000)


class Knowledge(Request):
    kind: Literal['knowledge']


def describe(job):
    return dict(id=job.id, kind=job.kind, state=job.state, requested=job.requested,
                options={k: v for k, v in job.options.items() if k not in ('config','_traceparent')},
                lexical_only=job.options['config'] == 'lexical', processed=job.processed,
                total=job.total, metrics=job.metrics, error=job.error, retries=job.retries,
                created_at=job.created_at, updated_at=job.updated_at)


@router.post('', status_code=202)
def submit(request: Annotated[Clean | Annotate | Knowledge, Field(discriminator='kind')],
           db: Session = Depends(get_db), user=Depends(require_admin)):
    try:
        config = configuration(request.kind)
    except BatchError:
        raise HTTPException(409, '请先配置标注模型并重启服务。') from None
    options = request.model_dump(exclude={'kind'})
    if obs.traceparent():
        options['_traceparent']=obs.traceparent()
    job = Job(kind=request.kind, slot=request.kind, created_by=user.id, options=dict(options, config=config))
    db.add(job)
    try:
        db.commit()
        notify()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, '已有同类任务，请先在任务中心查看、继续或取消。') from None
    obs.correlate('job.'+str(job.id))
    return describe(job)


@router.get('')
def history(limit: int = Query(15, ge=1, le=100), db: Session = Depends(get_db)):
    # 活跃任务始终可见，不被后续已完成的历史任务挤掉。
    items = db.query(Job).order_by(Job.slot.is_(None), Job.id.desc()).limit(limit).all()
    return [describe(job) for job in items]


@router.get('/{job_id}')
def detail(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, '任务不存在')
    obs.correlate('job.'+str(job.id))
    return describe(job)


@router.post('/{job_id}/{action}')
def change(job_id: int, action: Literal['pause', 'resume', 'cancel'], db: Session = Depends(get_db)):
    try:
        obs.correlate('job.'+str(job_id))
        return describe(control(db, job_id, action))
    except LookupError:
        db.rollback()
        raise HTTPException(404, '任务不存在') from None
    except ValueError:
        db.rollback()
        raise HTTPException(409, '当前任务状态不支持此操作，请刷新后重试。') from None
