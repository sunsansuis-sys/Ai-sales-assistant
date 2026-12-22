"""管理员显式触发模型评审。每个请求只处理一条，客户端可逐条展示进度并停止。"""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.deps import require_admin
from app.models.chat import StagingConversation as Stage
from app.models.database import get_db
from app.services.annotation import annotate, eligible
from app.services.quality_scorer import LLMQualityScorer, PROMPT_VERSION, model_config

router = APIRouter(prefix='/api/admin/annotations', tags=['Annotation'], dependencies=[Depends(require_admin)])


@router.get('/queue')
def queue(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    model, _, key = model_config()
    pending = eligible(db)
    tier = Stage.auto_flags['assessment']['tier'].as_string()
    counts = {name or 'unscored': n for name, n in pending.with_entities(tier, func.count()).group_by(tier)}
    # 失败样本只在显式重试时发送，避免自动循环不断扣费。
    def ids(condition):
        return [i for (i,) in pending.with_entities(Stage.id).filter(condition).order_by(Stage.id).limit(limit)]

    return dict(configured=bool(key), model=model if key else None, version=PROMPT_VERSION,
                counts=counts, ids=ids(tier.is_(None)), retry_ids=ids(tier == 'failed'))


@router.post('/{staging_id}')
def assess(staging_id: int, db: Session = Depends(get_db)):
    if not model_config()[2]:
        raise HTTPException(503, '请先配置 DeepSeek 或 OpenAI 密钥。清洗仍可使用本地规则。')
    try:
        return annotate(db, staging_id, LLMQualityScorer())
    except Exception:
        db.rollback()
        raise HTTPException(500, '评审未能保存，请检查服务配置与数据库状态。') from None
