# -*- coding: utf-8 -*-
"""
AiWxChat 后端主入口
"""
from fastapi import FastAPI, Depends, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.services.governance import AuditMiddleware, authorize
from app.routers import security
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import asyncio
from threading import Event, Thread
import sqlalchemy

from app.config import get_settings
from app.models.database import get_engine, get_session_local
from app.services import telemetry, mcp_client, rag_cache, capacity, jobs, rag
from app.routers import observability, media, agent, finetune, jobs, retrieval_eval
from app.services.jobs import worker_loop
from app.routers import annotation, chats, search, knowledge, export, filter, labeling, admin, custom, materials, auth, students, extractor, quiz, ai_chat, ecommerce, connectors, asr, standards
from app import migrate, releases

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    engine = get_engine()
    await asyncio.to_thread(migrate.upgrade, engine)
    app.state.release = await asyncio.to_thread(releases.record, engine, settings)
    if settings.mcp_pool_size:
        mcp_client.pool = mcp_client.Pool(settings.mcp_pool_size)
    stop = Event()
    app.state.workers = []
    if settings.job_worker_enabled:
        size = settings.job_workers if engine.dialect.name == 'postgresql' else 1
        for i in range(size):
            worker = Thread(target=worker_loop, args=(get_session_local(), stop, settings.job_poll_seconds),
                            name=f'pipeline-worker-{i}', daemon=True)
            worker.start()
            app.state.workers.append(worker)
    try:
        yield
    finally:
        stop.set()
        jobs.notify()
        await asyncio.gather(*(asyncio.to_thread(worker.join,5) for worker in app.state.workers))
        if mcp_client.pool:
            await mcp_client.pool.close()
            mcp_client.pool=None
        rag_cache.close()
        await asyncio.to_thread(rag.close_clients)
        await asyncio.to_thread(telemetry.shutdown)


# 创建应用
app = FastAPI(
    title="AiWxChat API",
    description="微信聊天记录知识库 API",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(AuditMiddleware)
app.add_middleware(telemetry.TraceMiddleware)


@app.exception_handler(capacity.Busy)
async def overloaded(request: Request, exc):
    return JSONResponse(status_code=503,content={'detail':'模型服务繁忙，请稍后重试'},headers={'Retry-After':'2'})


@app.get('/api/admin/performance', dependencies=[Depends(authorize)])
def performance():
    with capacity.lock:
        counters = dict(capacity.stats)
    pool = get_engine().pool
    return dict(counters=counters, pool=pool.status(), workers=len(app.state.workers),
                mcp_pools=len(mcp_client.pool.groups) if mcp_client.pool else 0)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc):
    # Invalid values may include credentials or a full customer conversation.
    return JSONResponse(status_code=422, content={'detail':'请求参数格式错误，请检查字段和取值'})

# 配置 CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 开发环境允许所有来源
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Trace-ID", "X-Tos-Key", "X-Total-Examples", "X-Total-Rows", "X-Total-Tags", "X-Format", "X-Knowledge-Items", "Content-Disposition"],
)

# Register business routes through one fail-closed permission boundary.
def protected(router):
    app.include_router(router, dependencies=[Depends(authorize)])


app.include_router(auth.router)
protected(security.router)
protected(chats.router)
protected(search.router)
protected(knowledge.router)
protected(export.router)
protected(filter.router)
protected(labeling.router)
protected(admin.router)
protected(standards.router)
protected(annotation.router)
protected(jobs.router)
protected(agent.router)
protected(media.router)
protected(observability.router)
protected(finetune.router)
protected(retrieval_eval.router)
protected(custom.router)
protected(materials.router)

protected(students.router)
protected(extractor.router)
protected(quiz.router)
protected(ai_chat.router)
protected(ecommerce.router)
protected(connectors.router)
protected(asr.router)


@app.get("/")
def root():
    """根路径"""
    return {
        "name": "AiWxChat API",
        "version": "1.0.0",
        "status": "running"
    }


@app.get("/health/live")
@app.get("/health")
def health_check():
    """健康检查"""
    return {"status": "healthy"}


@app.get("/health/ready")
def ready():
    workers = getattr(app.state, 'workers', [])
    healthy = not settings.job_worker_enabled or (bool(workers) and all(w.is_alive() for w in workers))
    try:
        with get_engine().connect() as conn:
            healthy = healthy and migrate.versions(conn) == [v for v,_ in migrate.STEPS]
            if conn.dialect.name == 'postgresql':
                healthy = healthy and bool(conn.scalar(sqlalchemy.text(
                    "SELECT 1 FROM pg_extension WHERE extname='vector'")))
    except Exception:
        healthy = False
    if not healthy:
        return JSONResponse(status_code=503, content={'status':'not_ready'})
    return {'status':'ready'}


@app.get('/api/admin/releases', dependencies=[Depends(authorize)])
def release_history():
    return dict(current=app.state.release, history=releases.history(get_engine()))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.debug
    )
