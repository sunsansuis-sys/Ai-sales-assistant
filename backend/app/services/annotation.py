"""待审对话精评。模型调用期间释放数据库连接，回写前再次检查审核状态和内容。"""
from app.services import telemetry as obs
from dataclasses import asdict
from datetime import datetime, timezone
from threading import Lock

from sqlalchemy.exc import IntegrityError

from app.models.chat import AnnotationCache, StagingConversation as Stage
from app.services.admin import MIN_TIMESTAMP
from app.services.annotation_rules import answered, classify_turns, rule_score
from app.services.cleaning import fingerprint
from app.services.filter import get_data_filter
from app.services.quality_scorer import LLMQualityScorer, PROMPT_VERSION, PROMPT, WEIGHTS, Usage

# 进程内按指纹串行处理相同对话，避免同时对同一份文本计费。
_locks = [Lock() for _ in range(64)]


def eligible(db):
    return db.query(Stage).filter(
        Stage.status == 'pending', Stage.start_time >= MIN_TIMESTAMP,
        ~Stage.session_id.like('%@chatroom'),
        Stage.reviewed_at.is_(None), Stage.reviewed_by.is_(None),
        Stage.human_category.is_(None), Stage.human_notes.is_(None),
        Stage.human_answer.is_(None), Stage.human_question.is_(None),
    )


def model_input(item):
    # 旧数据也只取结构化角色与内容，绝不回退到姓名、original_text 或原始聊天。
    turns = item.conversation_json
    if not isinstance(turns, list) or not turns:
        return None
    lines = []
    mask = get_data_filter().desensitize
    for turn in turns:
        if not isinstance(turn, dict) or turn.get('role') not in ('user', 'assistant'):
            return None
        if not isinstance(turn.get('content'), str) or not turn['content'].strip():
            return None
        speaker = '客户' if turn['role'] == 'user' else '客服'
        lines.append(f"{speaker}: {mask(turn['content'])}")
    return '\n'.join(lines)


@obs.observed('annotation.score')
def annotate(db, staging_id, scorer: LLMQualityScorer, *, commit=True, guard=None):
    usage = Usage()
    item = eligible(db).filter(Stage.id == staging_id).first()
    if not item:
        return dict(id=staging_id, state='skipped', usage=usage.report())
    text = model_input(item)
    snapshot = fingerprint([item.cleaned_text, item.conversation_json])
    complete = bool(text and answered(item.conversation_json) and item.conversation_json[-1]['role'] == 'assistant')
    key = fingerprint([PROMPT_VERSION, PROMPT, WEIGHTS, scorer.base_url, scorer.model, text, complete])
    db.rollback()

    with _locks[int(key[:2], 16) % len(_locks)]:
        cached = db.get(AnnotationCache, key)
        result = dict(cached.result) if cached else None
        db.rollback()
        if result:
            state = 'cached'
        elif not text or len(text) > 6000:
            state = 'failed'
            result = dict(tier='failed', error='invalid_length' if text else 'invalid_turns')
        else:
            score = scorer.score(text, complete=complete)
            usage = scorer.usage
            if score:
                state = 'scored'
                result = asdict(score)
            else:
                state = 'failed'
                result = dict(tier='failed', error=scorer.error)

        report = usage.report()
        if guard:
            guard()
        item = eligible(db).filter(Stage.id == staging_id).with_for_update().first()
        if not item or snapshot != fingerprint([item.cleaned_text, item.conversation_json]):
            db.rollback()
            return dict(id=staging_id, state='skipped', usage=report)
        flags = dict(item.auto_flags or {})
        previous = flags.get('assessment') or {}
        if previous.get('key') == key and previous.get('tier') in ('high', 'review', 'exclude'):
            db.rollback()
            return dict(id=staging_id, state='cached', tier=previous['tier'], usage=report)
        if state == 'scored':
            try:
                with db.begin_nested():
                    db.add(AnnotationCache(key=key, result=result))
                    db.flush()
            except IntegrityError:
                # 其他进程可能先提交了相同文本的评审结果。
                winner = db.get(AnnotationCache, key)
                if not winner:
                    raise
                result = dict(winner.result)
        if state != 'failed':
            item.auto_category = result['suggested_category']
            item.auto_quality_score = result['overall']
            flags['score_source'] = 'llm'
        elif text:
            item.auto_category = classify_turns(item.conversation_json)
            item.auto_quality_score = rule_score(item.conversation_json)
            flags['score_source'] = 'rules'
        else:
            item.auto_quality_score = None
            flags['score_source'] = 'none'
        flags['assessment'] = dict(
            **result, key=key, prompt_version=PROMPT_VERSION, model=scorer.model,
            cached=state == 'cached', usage=report, scored_at=datetime.now(timezone.utc).isoformat(),
        )
        item.auto_flags = flags
        if commit:
            db.commit()
        return dict(id=staging_id, state=state, tier=result['tier'], error=result.get('error'), usage=report)
