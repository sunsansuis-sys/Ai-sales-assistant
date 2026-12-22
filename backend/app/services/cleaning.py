"""确定性清洗规则。输入按 (timestamp, id) 排序，所有时间单位为秒。"""
from hashlib import sha256
import json
import re

from app.services.staging_text import normalize_conversation_json, rebuild_cleaned_text

RULE_VERSION = 'clean-v2'


def fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def can_extend(item, window_seconds):
    if not item or item.status != 'pending' or any((
        item.reviewed_at, item.reviewed_by, item.human_question, item.human_answer,
        item.human_category, item.human_notes,
    )):
        return False
    flags = item.auto_flags or {}
    return (
        flags.get('rule_version') == RULE_VERSION
        and flags.get('window_seconds') == window_seconds
        and flags.get('content_hash') == fingerprint([item.cleaned_text, item.conversation_json])
    )


def build_blocks(messages, data_filter, window_seconds, decisions, tail=None):
    """仅续接未修改的最后一段。迟到消息可单独成段，不重写审核历史。"""
    blocks = []
    block = None
    previous_key = None
    for msg in messages:
        if msg.status == 'rejected' and (
            msg.reviewed_by or msg.reviewed_at or (msg.auto_flags or {}).get('reason') != 'filtered_by_rule'
        ):
            decisions[msg.id] = ('rejected', False)
            continue
        if tail and msg.timestamp >= tail.end_time:
            if msg.timestamp - tail.end_time <= window_seconds:
                block = dict(
                    start_time=tail.start_time, end_time=tail.end_time,
                    original_text=tail.original_text, conversation_json=[dict(t) for t in tail.conversation_json],
                    message_ids=list(tail.source_message_ids), target=tail,
                )
                previous_key = tail.auto_flags.get('last_message_hash')
            tail = None

        role = 'assistant' if msg.is_sender else 'user'
        in_window = block is not None and msg.timestamp - block['end_time'] <= window_seconds
        last = block['conversation_json'][-1] if in_window else None
        contextual = bool(last and last['role'] != role and data_filter.is_business(last['content']))
        content, category, masked = data_filter.clean_message(
            msg.content, msg.msg_type, contextual=contextual
        )
        if not content:
            decisions[msg.id] = (category.value, masked)
            continue

        # 仅合并同角色相邻重发，保留每条来源 ID；数字、标点和否定词不做模糊替换。
        key = fingerprint([role, re.sub(r'[ \t]+', ' ', content)])
        duplicate = in_window and key == previous_key
        decisions[msg.id] = ('duplicate' if duplicate else 'kept', masked)
        if not in_window:
            block = dict(start_time=msg.timestamp, original_text='', conversation_json=[],
                         message_ids=[], target=None)
        if not blocks or blocks[-1] is not block:
            blocks.append(block)
        block['end_time'] = msg.timestamp
        block['message_ids'].append(msg.id)
        speaker = '客服' if msg.is_sender else '客户'
        # 暂存区对照文本保留逐条顺序，不额外复制敏感原文和联系人备注。
        block['original_text'] += f"{speaker}: {content}\n"
        block['last_message_hash'] = previous_key = key
        if duplicate:
            continue
        if last and last['role'] == role:
            last['content'] += '\n' + content
        else:
            block['conversation_json'].append(dict(
                role=role, content=content, msg_id=msg.id, timestamp=msg.timestamp,
                sender_name=speaker,
            ))

    for block in blocks:
        turns = normalize_conversation_json(block['conversation_json'])
        block['conversation_json'] = turns
        block['cleaned_text'] = rebuild_cleaned_text(turns)
    return blocks
