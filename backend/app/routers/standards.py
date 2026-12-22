"""Administrator maintenance of shared business knowledge."""
from datetime import datetime
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models.database import get_db
from app.models.standard import Standard, StandardQuestion
from app.services import governance as policy
from app.services.standards import phrase

router = APIRouter(prefix='/api/admin/standards', tags=['标准业务知识'])


class Content(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    category: Literal['商品介绍', '退款流程', '退换条件', '运费规则', '发货物流', '优惠活动', '销售话术', '常见问题']
    title: str = Field(min_length=2, max_length=120)
    aliases: list[str] = Field(default_factory=list, max_length=20)
    answer: str = Field(min_length=2, max_length=2000)


def serialize(row):
    return dict(id=row.id, revision=row.revision, draft=row.draft, live=row.live,
                updated=row.updated.isoformat() + 'Z')


def validate(content):
    questions = [content.title, *content.aliases]
    keys = [phrase(q) for q in questions]
    if any(not k or len(k) > 200 for k in keys) or len(keys) != len(set(keys)):
        raise HTTPException(422, '请检查重复或空白问法，每条问法最多 200 字。')
    for value in [*questions, content.answer]:
        if policy.guard(value) != value:
            raise HTTPException(422, '请移除个人信息或密钥。')
    return keys


def current(db, item_id, revision):
    row = db.query(Standard).filter_by(id=item_id).with_for_update().first()
    if not row:
        raise HTTPException(404, '条目已删除，请刷新列表。')
    if row.revision != revision:
        raise HTTPException(409, '其他人已更新此条目，请刷新列表后再编辑。')
    return row


def commit(db):
    try:
        db.commit()
    except (IntegrityError, StaleDataError):
        db.rollback()
        raise HTTPException(409, '问法已被其他已发布条目使用，或条目已更新，请刷新后检查。')


@router.get('')
def listing(db: Session = Depends(get_db)):
    return [serialize(row) for row in db.query(Standard).order_by(Standard.updated.desc(), Standard.id.desc())]


@router.post('')
def create(content: Content, db: Session = Depends(get_db)):
    validate(content)
    row = Standard(draft=content.model_dump())
    db.add(row)
    commit(db)
    return serialize(row)


@router.put('/{item_id}')
def edit(item_id: int, revision: int, content: Content, db: Session = Depends(get_db)):
    validate(content)
    row = current(db, item_id, revision)
    row.draft = content.model_dump()
    row.updated = datetime.utcnow()
    commit(db)
    return serialize(row)


@router.post('/{item_id}/{action}')
def release(item_id: int, action: Literal['publish', 'withdraw'], revision: int, db: Session = Depends(get_db)):
    row = current(db, item_id, revision)
    keys = validate(Content(**row.draft)) if action == 'publish' else []
    db.query(StandardQuestion).filter_by(standard_id=item_id).delete()
    row.live = row.draft if keys else None
    row.updated = datetime.utcnow()
    db.add_all(StandardQuestion(phrase=k, standard_id=item_id) for k in keys)
    commit(db)
    return serialize(row)


@router.delete('/{item_id}')
def delete(item_id: int, revision: int, db: Session = Depends(get_db)):
    row = current(db, item_id, revision)
    if row.live:
        raise HTTPException(409, '请先撤回已发布版本。')
    db.delete(row)
    commit(db)
    return {'deleted': item_id}
