# -*- coding: utf-8 -*-
"""
销售智能助手（AI 问答）对话历史持久化模型
"""
from datetime import datetime

from sqlalchemy import Column, Integer, String, DateTime

from .database import Base

from .chat import JSONB


class AIChatConversation(Base):
    """AI 助手会话：整段消息（含 sources 引用）存 JSON，供前端恢复历史"""
    __tablename__ = "ai_chat_conversations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    owner_id = Column(Integer, nullable=True)
    title = Column(String(200))                                  # 首问截断作为标题
    session_id = Column(String(100), nullable=True, index=True)  # 提问时绑定的微信会话上下文
    messages_json = Column(JSONB, nullable=False, default=[])
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
