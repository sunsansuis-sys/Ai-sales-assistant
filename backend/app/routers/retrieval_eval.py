"""只运行内置合成集。业务库实验由本地 CLI 显式发起。"""
from fastapi import APIRouter, Depends, Query

from app.deps import require_admin
from app.services.retrieval_demo import run_demo

router = APIRouter(prefix='/api/admin/retrieval-eval', tags=['Evaluation'], dependencies=[Depends(require_admin)])


@router.post('/demo')
def demo(k: int = Query(5, ge=1, le=20)):
    return run_demo(k)
