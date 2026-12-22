"""Admin read model. Summaries never load the (much larger) span payloads."""
from collections import Counter, defaultdict
from math import ceil
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import defer

from app.config import get_settings
from app.deps import require_admin
from app.models.database import get_db
from app.models.telemetry import Operation
from app.services import telemetry

router=APIRouter(prefix='/api/admin/observability',tags=['Observability'],dependencies=[Depends(require_admin)])
LIMIT=5000


def percentile(values,p):
    if not values:
        return None
    return round(sorted(values)[ceil(len(values)*p/100)-1],2)


def aggregate(rows, start, end, slow):
    reasons=Counter()
    failures=Counter()
    models=defaultdict(Counter)
    routes=defaultdict(list)
    buckets=[dict(start=start+i*(end-start)//12,count=0,errors=0,degraded=0) for i in range(12)]
    durations=[[] for _ in buckets]
    for row in rows:
        routes[row.route].append(row.duration)
        bucket=max(0,min(11,(row.started-start)*12//(end-start)))
        durations[bucket].append(row.duration)
        point=buckets[bucket]
        point['count']+=1
        point['errors']+=int(row.status=='error')
        point['degraded']+=int(bool(row.summary['fallbacks']))
        reasons.update(row.summary['fallbacks'])
        if row.status=='error':
            failures[row.summary.get('failure') or 'http_'+str(row.code)]+=1
        for model,counts in row.summary['models'].items():
            models[model].update(counts)
    for bucket,values in zip(buckets,durations):
        bucket['p95']=percentile(values,95)
    times=[r.duration for r in rows]
    return dict(count=len(rows),errors=sum(failures.values()),rejected=sum(r.status=='rejected' for r in rows),
                degraded=sum(b['degraded'] for b in buckets),slow=sum(t>=slow for t in times),
                p50=percentile(times,50),p95=percentile(times,95),p99=percentile(times,99),
                fallbacks=reasons,failures=failures,models=models,trend=buckets,
                routes=[dict(name=k,count=len(v),p95=percentile(v,95)) for k,v in
                        sorted(routes.items(),key=lambda x:-len(x[1]))])


def brief(row):
    return dict(id=row.id,trace=row.trace,group_id=row.group_id,started=row.started,route=row.route,
                status=row.status,duration=row.duration,code=row.code,summary=row.summary)


@router.get('')
def dashboard(minutes:int=Query(60,ge=1,le=10080),
              status:Literal['all','error','degraded','rejected','ok','slow']='all',
              trace:str=Query('',max_length=32,pattern='^([a-f0-9]{32})?$'),
              group:str=Query('',max_length=64),route:str=Query('',max_length=160),
              db=Depends(get_db)):
    cfg=get_settings()
    end=int(time.time()*1000)
    start=end-min(minutes,cfg.observability_retention_days*1440)*60000
    q=db.query(Operation).options(defer(Operation.spans)).filter(Operation.started.between(start,end))
    if trace:
        q=q.filter(Operation.trace==trace)
    if group:
        q=q.filter(Operation.group_id==group)
    if route:
        q=q.filter(Operation.route==route)
    if status=='slow':
        q=q.filter(Operation.duration>=cfg.observability_slow_ms)
    elif status!='all':
        q=q.filter(Operation.status==status)
    rows=q.order_by(Operation.started.desc(),Operation.id.desc()).limit(LIMIT+1).all()
    return dict(**aggregate(rows[:LIMIT],start,end,cfg.observability_slow_ms),
                start=start,end=end,limited=len(rows)>LIMIT,records=[brief(r) for r in rows[:60]],
                slow_ms=cfg.observability_slow_ms,enabled=cfg.observability_enabled,available=telemetry.available(),
                otlp=bool(cfg.otel_exporter_otlp_endpoint),lost=telemetry.lost)


@router.get('/{operation_id}')
def detail(operation_id:int,db=Depends(get_db)):
    row=db.get(Operation,operation_id)
    if not row or row.started < (time.time()-get_settings().observability_retention_days*86400)*1000:
        raise HTTPException(404,'链路不存在或已过期')
    return dict(**brief(row),spans=row.spans)
