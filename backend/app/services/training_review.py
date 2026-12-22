"""Bind a training-specific, individual approval to the fields actually used for SFT."""
from app.services.cleaning import fingerprint


def review_digest(row):
    return fingerprint([row.id, row.session_id, row.source_message_ids, row.conversation_json,
                        row.cleaned_text, row.human_question, row.human_answer,
                        row.human_category or row.auto_category])


def clear_training_review(row):
    flags = dict(row.auto_flags or {})
    if 'training_review' in flags:
        flags.pop('training_review')
        row.auto_flags = flags


def consent(row, reviewer):
    row.auto_flags = dict(row.auto_flags or {}, training_review={
        'digest': review_digest(row), 'reviewer_id': reviewer.id,
        'time': row.reviewed_at.isoformat(), 'individual': True,
    })


def valid_consent(row):
    flags = row.auto_flags or {}
    if not isinstance(flags, dict):
        return False
    record = flags.get('training_review')
    return (isinstance(record, dict) and record.get('individual') is True and
            type(record.get('reviewer_id')) is int and record['reviewer_id'] > 0 and
            bool(row.reviewed_at) and record.get('time') == row.reviewed_at.isoformat() and
            record.get('digest') == review_digest(row))
