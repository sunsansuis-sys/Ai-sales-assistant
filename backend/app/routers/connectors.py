# -*- coding: utf-8 -*-
"""
连接器中心 API：店铺同步 / 抖音发布 / WhatsApp 拉取
当前全部走 Mock；.env 配好密钥后 mode 切 live，由 Live 实现类接管（TODO 桩会明确报错指引）。
"""
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc, func
from sqlalchemy.orm import Session as DBSession

from app.models.database import get_db
from app.models.ecommerce import EcConnectorJob
from app.services import connectors as conn_mod
from app.services.connectors import ConnectorNotConfigured

router = APIRouter(prefix="/api/connectors", tags=["connectors"])


class PublishRequest(BaseModel):
    title: str
    topic: Optional[str] = ""


class FetchChatsRequest(BaseModel):
    since_days: int = 7


@router.get("")
def list_connectors(db: DBSession = Depends(get_db)):
    items = []
    for c in conn_mod.all_connectors():
        d = c.describe()
        last = db.query(EcConnectorJob).filter(
            EcConnectorJob.connector_key == c.key).order_by(desc(EcConnectorJob.started_at)).first()
        d["last_job"] = None
        if last:
            d["last_job"] = {
                "action": last.action, "status": last.status,
                "message": last.message, "started_at": last.started_at.isoformat() if last.started_at else None,
            }
        d["job_count"] = db.query(func.count(EcConnectorJob.id)).filter(
            EcConnectorJob.connector_key == c.key).scalar()
        items.append(d)
    return {"items": items,
            "note": "配置 .env 中的密钥即切换 live 模式（入口在 services/connectors.py 的 Live* 类）"}


@router.get("/jobs")
def list_jobs(
    connector_key: Optional[str] = None,
    page: int = Query(1, ge=1), page_size: int = Query(30, ge=1, le=100),
    db: DBSession = Depends(get_db),
):
    q = db.query(EcConnectorJob)
    if connector_key:
        q = q.filter(EcConnectorJob.connector_key == connector_key)
    total = q.count()
    rows = q.order_by(desc(EcConnectorJob.id)).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [{
        "id": j.id, "connector_key": j.connector_key, "action": j.action,
        "mode": j.mode, "status": j.status, "message": j.message,
        "items_processed": j.items_processed,
        "payload": j.payload or {},
        "started_at": j.started_at.isoformat() if j.started_at else None,
        "finished_at": j.finished_at.isoformat() if j.finished_at else None,
    } for j in rows], "total": total, "page": page, "page_size": page_size}


def _run(db: DBSession, key: str, method: str, *args, **kwargs):
    c = conn_mod.get_connector(key)
    fn = getattr(c, method, None)
    if fn is None:
        raise HTTPException(400, f"连接器 {c.name} 不支持 {method}")
    try:
        result = fn(db, *args, **kwargs)
    except ConnectorNotConfigured as e:
        conn_mod.record_job(db, c, method, {"message": str(e), "preview": []}, failed=True)
        raise HTTPException(501, str(e))
    except NotImplementedError as e:
        conn_mod.record_job(db, c, method, {"message": str(e), "preview": []}, failed=True)
        raise HTTPException(501, str(e))
    job = conn_mod.record_job(db, c, method, result)
    return {"connector": c.describe(), "job_id": job.id, **result}


@router.post("/{key}/sync-products")
def sync_products(key: str, db: DBSession = Depends(get_db)):
    return _run(db, key, "sync_products")


@router.post("/{key}/sync-orders")
def sync_orders(key: str, db: DBSession = Depends(get_db)):
    return _run(db, key, "sync_orders")


@router.post("/{key}/publish")
def publish(key: str, body: PublishRequest, db: DBSession = Depends(get_db)):
    return _run(db, key, "publish_video", body.title, body.topic or "")


@router.post("/{key}/fetch-chats")
def fetch_chats(key: str, body: FetchChatsRequest, db: DBSession = Depends(get_db)):
    return _run(db, key, "fetch_chats", since_days=max(1, min(body.since_days, 90)))
