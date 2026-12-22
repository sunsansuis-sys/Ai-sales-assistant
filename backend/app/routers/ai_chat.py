# -*- coding: utf-8 -*-
"""
销售智能助手 对话历史持久化 API
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session as DBSession
from sqlalchemy import desc, func
from typing import List, Optional
from pydantic import BaseModel, Field

from app.services import governance as policy
from app.models.database import get_db
from app.models.ai_chat import AIChatConversation

router = APIRouter(prefix="/api/ai-chat", tags=["ai-chat"])


class ConversationSave(BaseModel):
    """整段会话保存请求（前端每次回答结束后全量提交）"""
    messages: List[dict] = Field(..., description="消息列表 [{role,content,sources?,timestamp}]")
    title: Optional[str] = Field(None, max_length=200)
    session_id: Optional[str] = Field(None, max_length=100)


class ConversationSummary(BaseModel):
    id: int
    title: Optional[str]
    session_id: Optional[str]
    message_count: int
    created_at: Optional[object]
    updated_at: Optional[object]


def owned(db):
    actor = policy.state.get()['actor']
    return policy.visible(db.query(AIChatConversation).filter_by(owner_id=actor), AIChatConversation.session_id)


def _derive_title(messages: List[dict]) -> str:
    for m in messages:
        if m.get("role") == "user" and not str(m.get("content", "")).startswith("[优化反馈]"):
            return str(m["content"])[:60]
    return "新对话"


@router.get("/conversations", response_model=List[ConversationSummary])
def list_conversations(db: DBSession = Depends(get_db)):
    rows = owned(db).order_by(desc(AIChatConversation.updated_at)).all()
    return [
        ConversationSummary(
            id=r.id,
            title=policy.review(r.title),
            session_id=r.session_id,
            message_count=len(r.messages_json or []),
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in rows
    ]


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, db: DBSession = Depends(get_db)):
    row = owned(db).filter(AIChatConversation.id == conversation_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {
        "id": row.id,
        "title": policy.review(row.title),
        "session_id": row.session_id,
        "messages": policy.review(row.messages_json or []),
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


@router.post("/conversations", response_model=ConversationSummary)
def create_conversation(data: ConversationSave, db: DBSession = Depends(get_db)):
    if not data.messages:
        raise HTTPException(status_code=400, detail="messages 不能为空")
    row = AIChatConversation(
        owner_id=policy.state.get()['actor'],
        title=policy.review((data.title or _derive_title(data.messages))[:200]),
        session_id=policy.scope_for(data.session_id),
        messages_json=policy.review(data.messages),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return ConversationSummary(
        id=row.id, title=row.title, session_id=row.session_id,
        message_count=len(row.messages_json or []),
        created_at=row.created_at, updated_at=row.updated_at,
    )


@router.put("/conversations/{conversation_id}", response_model=ConversationSummary)
def update_conversation(conversation_id: int, data: ConversationSave, db: DBSession = Depends(get_db)):
    row = owned(db).filter(AIChatConversation.id == conversation_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="会话不存在")
    if data.session_id is not None and row.session_id != data.session_id:
        policy.deny('scope_denied', '不能更改历史记录的会话范围')
    row.messages_json = policy.review(data.messages)
    row.title = policy.review((data.title or row.title or _derive_title(data.messages))[:200])
    db.commit()
    db.refresh(row)
    return ConversationSummary(
        id=row.id, title=row.title, session_id=row.session_id,
        message_count=len(row.messages_json or []),
        created_at=row.created_at, updated_at=row.updated_at,
    )


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, db: DBSession = Depends(get_db)):
    row = owned(db).filter(AIChatConversation.id == conversation_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="会话不存在")
    db.delete(row)
    db.commit()
    return {"message": "会话已删除", "id": conversation_id}
