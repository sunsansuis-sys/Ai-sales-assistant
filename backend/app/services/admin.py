# -*- coding: utf-8 -*-
"""
后台管理服务
用于数据预处理、会话流构建、Q&A提取等
"""
from typing import List, Dict, Optional
from datetime import datetime
from collections import Counter
from sqlalchemy import select

from app.models.chat import RawChat, StagingConversation, LabelStatus, CleaningDecision
from app.services.filter import get_data_filter
from app.services.annotation_rules import classify_turns, rule_score
from app.services.cleaning import RULE_VERSION, build_blocks, can_extend, fingerprint

# 时间过滤：只处理 2025年10月 及以后的数据
# 2025-10-01 00:00:00 北京时间 的 Unix 时间戳（秒级）
MIN_TIMESTAMP = 1759248000  # 2025-10-01 00:00:00 CST


def eligible_messages(db):
    data_filter = get_data_filter()
    query = db.query(RawChat).filter(
        RawChat.timestamp >= MIN_TIMESTAMP, ~RawChat.session_id.like('%@chatroom'),
    )
    if data_filter.BLACKLIST_SESSIONS:
        query = query.filter(~RawChat.session_id.in_(data_filter.BLACKLIST_SESSIONS))
    if data_filter.WHITELIST_SESSIONS:
        query = query.filter(RawChat.session_id.in_(data_filter.WHITELIST_SESSIONS))
    return query


def pending_messages(db):
    recorded = select(CleaningDecision.raw_id).where(CleaningDecision.raw_id == RawChat.id)
    return eligible_messages(db).filter(~recorded.exists())


class AdminService:
    """后台管理服务"""
    
    def __init__(self):
        self.data_filter = get_data_filter()
    
    def preprocess_session(self, db_session, session_id: str, window_seconds: int = 300,
                           metrics=None, *, preview=False) -> int:
        """同一会话的决策和暂存数据原子提交。失败时由调用方回滚并重试。"""
        if window_seconds <= 0:
            raise ValueError("对话窗口必须大于零")
        messages = pending_messages(db_session).filter(RawChat.session_id == session_id).order_by(
            RawChat.timestamp, RawChat.id
        ).all()
        created = self.stage_messages(db_session, session_id, messages, window_seconds, metrics, preview)
        if messages and not preview:
            db_session.commit()
        return created

    def stage_messages(self, db_session, session_id, messages, window_seconds, metrics, preview=False):
        """处理已按时间排好的单会话消息页，由调用方统一提交进度和业务数据。"""
        if not messages:
            return 0

        decisions = {}
        history = db_session.query(StagingConversation).filter(
            StagingConversation.session_id == session_id
        )
        # 兼容升级前的标注和手工合并，按来源 ID 核对，不能按起止时间去重。
        covered = set()
        for (ids,) in history.filter(
            StagingConversation.end_time >= messages[0].timestamp,
            StagingConversation.start_time <= messages[-1].timestamp,
        ).with_entities(StagingConversation.source_message_ids):
            covered.update(ids or [])
        for msg in messages:
            if msg.id in covered:
                decisions[msg.id] = ('existing', False)

        tail_query = history.order_by(
            StagingConversation.end_time.desc(), StagingConversation.id.desc()
        )
        tail = (tail_query if preview else tail_query.with_for_update()).first()
        if not can_extend(tail, window_seconds):
            tail = None
        blocks = build_blocks(
            (msg for msg in messages if msg.id not in covered), self.data_filter,
            window_seconds, decisions, tail
        )
        created = sum(block['target'] is None for block in blocks)
        if not preview:
            for block in blocks:
                item = self._stage_block(block, session_id, window_seconds)
                if block['target'] is None:
                    db_session.add(item)
            db_session.bulk_insert_mappings(CleaningDecision, [
                dict(raw_id=raw_id, outcome=outcome, masked=masked, rule_version=RULE_VERSION)
                for raw_id, (outcome, masked) in decisions.items()
            ])
            db_session.flush()
        if metrics is not None:
            metrics.update(Counter(outcome for outcome, _ in decisions.values()))
            metrics['masked'] += sum(masked for _, masked in decisions.values())
            metrics['scanned'] += len(decisions)
            metrics['extended'] += len(blocks) - created
        return created

    def _build_conversation_blocks(self, messages: List[RawChat], window_seconds: int) -> List[Dict]:
        return build_blocks(messages, self.data_filter, window_seconds, {})

    def _stage_block(self, block, session_id, window_seconds):
        item = block['target'] or StagingConversation(session_id=session_id, status='pending')
        item.original_text = block['original_text']
        item.cleaned_text = block['cleaned_text']
        item.conversation_json = block['conversation_json']
        item.source_message_ids = block['message_ids']
        item.start_time = block['start_time']
        item.end_time = block['end_time']
        item.auto_question, item.auto_answer = self._extract_qa(item.conversation_json)
        item.auto_category = classify_turns(item.conversation_json)
        item.auto_quality_score = rule_score(item.conversation_json)
        flags = dict(score_source='rules', too_short=len(item.cleaned_text) < 50)
        item.auto_flags = dict(
            flags, rule_version=RULE_VERSION, window_seconds=window_seconds,
            last_message_hash=block['last_message_hash'],
            content_hash=fingerprint([item.cleaned_text, item.conversation_json]),
        )
        return item

    @staticmethod
    def _extract_qa(turns):
        """选择最近一组实际客户发言和紧接着的客服回复，不编造回答。"""
        for i in range(len(turns) - 1, 0, -1):
            if turns[i - 1]['role'] == 'user' and turns[i]['role'] == 'assistant':
                return turns[i - 1]['content'], turns[i]['content']
        return None, None

    def merge_messages(self, message_ids: List[int], 
                      db_session) -> Optional[StagingConversation]:
        """
        合并多条消息为一个对话块
        """
        messages = db_session.query(RawChat).filter(
            RawChat.id.in_(message_ids),
            RawChat.timestamp >= MIN_TIMESTAMP  # 只处理2025年10月以后的数据
        ).order_by(RawChat.timestamp, RawChat.id).all()
        if not messages or len({m.session_id for m in messages}) != 1:
            return None
        session_id = messages[0].session_id
        if session_id.endswith('@chatroom') or self.data_filter.filter_session(session_id):
            return None

        span = messages[-1].timestamp - messages[0].timestamp
        blocks = self._build_conversation_blocks(messages, span + 1)
        if not blocks:
            return None
        staging = self._stage_block(blocks[0], session_id, None)
        db_session.add(staging)
        db_session.commit()
        return staging

    def publish_to_production(self, staging_id: int, db_session) -> bool:
        """
        发布暂存区对话到生产区（创建LabeledConversation）
        """
        staging = db_session.query(StagingConversation).filter(
            StagingConversation.id == staging_id
        ).first()
        
        if not staging or staging.status != LabelStatus.APPROVED.value:
            return False
        
        # 创建LabeledConversation（如果不存在）
        from app.models.chat import LabeledConversation
        
        candidates = db_session.query(LabeledConversation).filter(
            LabeledConversation.session_id == staging.session_id,
            LabeledConversation.start_time == staging.start_time,
            LabeledConversation.end_time == staging.end_time
        )
        existing = next((item for item in candidates
                         if item.source_message_ids == staging.source_message_ids), None)

        if existing:
            # 更新现有记录
            existing.conversation_text = staging.cleaned_text
            existing.conversation_json = staging.conversation_json
            existing.human_category = staging.human_category or staging.auto_category
            existing.human_quality = 'high' if staging.auto_quality_score and staging.auto_quality_score >= 7 else 'medium'
            existing.status = LabelStatus.APPROVED.value
        else:
            # 创建新记录
            labeled = LabeledConversation(
                conversation_text=staging.cleaned_text,
                conversation_json=staging.conversation_json,
                session_id=staging.session_id,
                source_message_ids=staging.source_message_ids,
                start_time=staging.start_time,
                end_time=staging.end_time,
                auto_category=staging.auto_category,
                auto_quality_score=staging.auto_quality_score,
                auto_flags=staging.auto_flags,
                human_category=staging.human_category or staging.auto_category,
                human_quality='high' if staging.auto_quality_score and staging.auto_quality_score >= 7 else 'medium',
                status=LabelStatus.APPROVED.value,
                labeled_by=staging.reviewed_by,
                labeled_at=staging.reviewed_at or datetime.utcnow()
            )
            db_session.add(labeled)
        
        db_session.commit()
        return True
