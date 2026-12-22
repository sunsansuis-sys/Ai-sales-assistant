"""Read-only source-time cohorts. Message outcomes and conversation counts have different denominators."""
from collections import Counter
from itertools import groupby
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import and_, case, func, inspect

from app.models.chat import CleaningDecision as Decision, RawChat, StagingConversation as Stage
from app.services.admin import MIN_TIMESTAMP, eligible_messages
from app.services.cleaning import RULE_VERSION, build_blocks
from app.services.filter import ContentCategory, get_data_filter

DAY = 86400
CST = timezone(timedelta(hours=8))
FILTERED = tuple(c.value for c in ContentCategory if c != ContentCategory.VALUABLE)
OUTCOMES = ('kept', 'duplicate', 'existing', 'rejected', *FILTERED)
SCORED = ('high', 'review', 'exclude')
Issue = Literal['approved_conflict', 'partial_edit', 'failed', 'needs_review', 'unscored', 'reclassified']


def visible_stages(db):
    return db.query(Stage).filter(Stage.start_time >= MIN_TIMESTAMP, ~Stage.session_id.like('%@chatroom'))


def tier_field():
    return Stage.auto_flags['assessment']['tier'].as_string()


def issue_filters():
    """Use the exact same predicates in the overview and the paginated work list."""
    tier = tier_field()
    approved, pending = Stage.status == 'approved', Stage.status == 'pending'

    def present(col):
        return func.length(func.trim(func.coalesce(col, ''))) > 0

    question, answer = present(Stage.human_question), present(Stage.human_answer)
    return {
        'approved_conflict': and_(approved, tier == 'exclude'),
        'partial_edit': and_(Stage.status != 'rejected', question != answer),
        'failed': and_(pending, tier == 'failed'),
        'needs_review': and_(pending, tier.in_(('review', 'exclude'))),
        'unscored': and_(pending, tier.is_(None)),
        'reclassified': and_(approved, present(Stage.human_category), present(Stage.auto_category),
                             Stage.human_category != Stage.auto_category),
    }


def counted(condition):
    return func.count(case((condition, 1)))


def message_counts(db, start, stop, available):
    if not available:
        total = eligible_messages(db).filter(RawChat.timestamp >= start, RawChat.timestamp < stop).count()
        return dict(total=total, recorded=0, missing=total, masked=0, filtered=0,
                    outcomes=dict.fromkeys((*OUTCOMES, 'other'), 0))
    query = eligible_messages(db).outerjoin(Decision, Decision.raw_id == RawChat.id).filter(
        RawChat.timestamp >= start, RawChat.timestamp < stop)
    outcomes = dict.fromkeys((*OUTCOMES, 'other'), 0)
    missing = masked = 0
    for outcome, count, changed in query.with_entities(
            Decision.outcome, func.count(), counted(Decision.masked.is_(True))
    ).group_by(Decision.outcome):
        if outcome is None:
            missing = count
        else:
            outcomes[outcome if outcome in OUTCOMES else 'other'] += count
            masked += changed
    recorded = sum(outcomes.values())
    return dict(total=recorded + missing, recorded=recorded, missing=missing, masked=masked,
                filtered=sum(outcomes[k] for k in FILTERED), outcomes=outcomes)


def stage_counts(db, start, stop):
    tier = tier_field()
    conditions = {
        'pending': Stage.status == 'pending',
        'approved': Stage.status == 'approved',
        'rejected': Stage.status == 'rejected',
        'scored': tier.in_(SCORED),
        'failed_assessments': tier == 'failed',
        'high': tier == 'high',
        'unknown_tier': and_(tier.isnot(None), ~tier.in_((*SCORED, 'failed'))),
    }
    issues = issue_filters()
    counts = visible_stages(db).filter(Stage.start_time >= start, Stage.start_time < stop).with_entities(
        func.count().label('total'),
        *(counted(expr).label(k) for k, expr in {**conditions, **issues}.items())
    ).one()._asdict()
    counts['issues'] = {k: counts.pop(k) for k in issues}
    return counts


def cohort(db, start, stop, available):
    messages = message_counts(db, start, stop, available)
    messages["available"] = available
    stages = stage_counts(db, start, stop)
    def ratio(a, b):
        return a / b if b else None

    rates = dict(
        coverage=ratio(messages['recorded'], messages['total']) if available else None,
        assessed=ratio(stages['scored'], stages['total']),
        failure=ratio(stages['failed_assessments'], stages['scored'] + stages['failed_assessments']),
        approval=ratio(stages['approved'], stages['approved'] + stages['rejected']),
    )
    return dict(from_ts=start, before_ts=stop, start=datetime.fromtimestamp(start, CST).date(),
                end=datetime.fromtimestamp(stop - 1, CST).date(), messages=messages, stages=stages, rates=rates)


def overview(db, days=7, end=None):
    if days not in (0, 7, 30):
        raise ValueError('Unsupported window')
    if end is None:
        # Imported history may be much older than today. Ignore malformed millisecond timestamps.
        latest = max(eligible_messages(db).filter(RawChat.timestamp < 4102444800).with_entities(
            func.max(RawChat.timestamp)).scalar() or 0,
            visible_stages(db).filter(Stage.start_time < 4102444800).with_entities(
                func.max(Stage.start_time)).scalar() or 0)
        if not latest:
            return dict(days=days, current=None, previous=None)
        end = datetime.fromtimestamp(latest, CST).date()
    stop = int(datetime(end.year, end.month, end.day, tzinfo=CST).timestamp()) + DAY
    if stop <= MIN_TIMESTAMP or stop > 4102444800:
        raise ValueError('Invalid end date')
    span = days * DAY
    start = max(MIN_TIMESTAMP, stop - span) if days else MIN_TIMESTAMP
    available = inspect(db.connection()).has_table(Decision.__tablename__)
    previous = cohort(db, start - span, start, available) if days and start - span >= MIN_TIMESTAMP else None
    return dict(days=days, current=cohort(db, start, stop, available), previous=previous)


MAX_MESSAGES = 10000
MAX_CHARACTERS = 5000000


class ReplayLimit(ValueError):
    pass


def replay(db, start, stop, window_seconds):
    """Rebuild an isolated interval in memory, without extending or overwriting stored conversations."""
    if start < MIN_TIMESTAMP or start >= stop or stop > 4102444800 or not 60 <= window_seconds <= 3600:
        raise ReplayLimit('时间范围或分段间隔无效')
    source = eligible_messages(db).filter(RawChat.timestamp >= start, RawChat.timestamp < stop)
    # Bound the preflight query as well as the streamed query. Never return a partial sample.
    limited = source.with_entities(func.length(RawChat.content).label('chars')).limit(MAX_MESSAGES+1).subquery()
    count, chars = db.query(func.count(), func.sum(limited.c.chars)).select_from(limited).one()
    if count > MAX_MESSAGES or (chars or 0) > MAX_CHARACTERS:
        raise ReplayLimit('单次试算最多 10,000 条消息、500 万字符，请缩短日期范围')
    rows = source.with_entities(
        RawChat.session_id, RawChat.id, RawChat.timestamp, RawChat.is_sender, RawChat.content,
        RawChat.msg_type, RawChat.status, RawChat.reviewed_by, RawChat.reviewed_at, RawChat.auto_flags
    ).order_by(RawChat.session_id, RawChat.timestamp, RawChat.id).limit(MAX_MESSAGES+1).yield_per(256)
    stats = Counter()
    outcomes = Counter()
    data_filter = get_data_filter()
    for _, messages in groupby(rows, key=lambda row: row.session_id):
        decisions = {}
        blocks = build_blocks(messages, data_filter, window_seconds, decisions)
        stats['blocks'] += len(blocks)
        stats['paired'] += sum(len(block['conversation_json']) >= 2 for block in blocks)
        for outcome, masked in decisions.values():
            outcomes[outcome] += 1
            stats['masked'] += int(masked)
    if sum(outcomes.values()) != count:
        raise ReplayLimit('试算期间数据量发生变化，请刷新后重试')
    return dict(rule_version=RULE_VERSION, from_ts=start, before_ts=stop, window_seconds=window_seconds,
                total=count, blocks=stats['blocks'], paired=stats['paired'], masked=stats['masked'],
                filtered=sum(outcomes[k] for k in FILTERED), outcomes=dict(outcomes))
