"""Read-only database provenance audit and offline, per-conversation human review."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import secrets
from types import SimpleNamespace

from runtime import configure, PROJECT, ROOT, name

# Contacts and synthetic server ID range in scripts/generate_fake_data.py.
DEMO_IDS = set(re.findall(r'"wxid"\s*:\s*"([^"]+)"',
                         (PROJECT/'scripts/generate_fake_data.py').read_text(encoding='utf-8')))
CATEGORIES = {'sales','objection','closing','followup','product','price','logistics','aftersale',
              'refund','crossborder','review','repurchase','qa','knowledge','course'}
EXTRA = [
    (r'(?:订单号?|快递单号|运单号|流水号|支付单号|验证码|动态码|取件码|手机号|电话|银行卡号|账号)\s*[:=是为]?\s*[a-zA-Z0-9_-]{4,}', '[编号]'),
    (r'(?:(?:我叫|我的名字是|联系人|收件人|收货人|姓名)[:=是为 ]*)[\u4e00-\u9fff·]{2,8}', '[姓名]'),
    (r'(?:收货地址|寄到|送到|住在|地址是|住址)[:=为 ]*[^，,。\n；;]{4,}', '[地址]'),
    (r'(?<!\d)(?:\d[\s.()（）-]*){7,}(?!\d)', '[号码]'),
    (r'(?i)(?:微信号?|wx|v信|qq号?)\s*[:=是为]?\s*[a-z0-9_-]{5,}', '[账号]'),
    (r'(?i)(?:[a-z][a-z0-9_-]{2,}\d{5,}[a-z0-9_-]*)', '[编号]'),
]
UNSAFE = re.compile(r'<\||\|>|@\w|wxid_|https?://|(?:\d\D{0,2}){7}|'
                    r'[\u4e00-\u9fff]{2,}(?:路|街道|小区|弄|巷)\s*\d|'
                    r'(?:验证码|动态码|取件码)\D{0,4}\d{4,}|[一二三四五六七八九零〇幺]{7,}', re.I)


def demo(session, server_id=None):
    if isinstance(server_id, str) and re.fullmatch(r'\d{19}', server_id):
        server_id = int(server_id)
    return (session in DEMO_IDS or bool(re.fullmatch(r'wxid_ec\d{4}', session or ''))
            or (isinstance(server_id, int) and 9000000000000000000 <= server_id < 9000000000000100000))


def redact(text, aliases=()):
    from app.services.filter import get_data_filter
    if not isinstance(text, str):
        raise ValueError('invalid_text')
    text = get_data_filter().normalize(text)
    if re.search(r'[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]', text.replace('\r\n','\n')):
        raise ValueError('control_character')
    for alias in sorted(set(aliases), key=len, reverse=True):
        if len(alias) >= 2 and alias not in ('客户','客服','用户','销售','自己'):
            text = text.replace(alias, '[联系人]')
    text = re.sub(EXTRA[0][0], EXTRA[0][1], text)
    text = get_data_filter().desensitize(text)
    for pattern, repl in EXTRA[1:]:
        text = re.sub(pattern, repl, text)
    useful = re.sub(r'\[[^]]+\]|手机号|收货地址|收件人|电话|微信号|订单号|验证码|身份证号?|姓名', '', text)
    if UNSAFE.search(text) or not re.search(r'\w', useful):
        raise ValueError('residual_or_empty')
    return text


def clean_turns(turns, aliases=()):
    if not isinstance(turns, list) or not turns or len(turns) % 2 or len(turns) > 32:
        raise ValueError('structure')
    result = []
    for i, t in enumerate(turns):
        if not isinstance(t, dict) or t.get('role') != ('user','assistant')[i % 2]:
            raise ValueError('structure')
        result.append(dict(role=t['role'], content=redact(t.get('content'), aliases)))
    return result


def as_row(i, session, category, turns):
    return SimpleNamespace(id=i, session_id=session, human_category=category,
                           status='approved', auto_flags={}, human_question=None, human_answer=None,
                           conversation_json=turns)


def checked_stage(row, raw, min_score=None):
    from app.services.sft_data import example
    from app.services.training_review import valid_consent
    if demo(row.session_id) or any(demo(r.session_id, r.msg_server_id) for r in raw.values()):
        return 'demo_source'
    if row.status != 'approved' or not row.reviewed_at or not (row.reviewed_by or '').strip():
        return 'missing_review'
    if row.reviewed_by.strip().lower() in {'system','auto','llm','robot','bot','script'}:
        return 'automatic_review'
    if not row.session_id or row.session_id.endswith('@chatroom'):
        return 'not_private'
    if row.updated_at and (row.updated_at - row.reviewed_at).total_seconds() > 1:
        return 'stale_review'
    if not valid_consent(row):
        return 'no_individual_training_approval'
    if not raw or not row.source_message_ids or len(raw) != len(row.source_message_ids) or any(
        r.session_id != row.session_id or r.msg_type != 1 or r.status == 'rejected' for r in raw.values()
    ):
        return 'unverified_source'
    category = row.human_category or row.auto_category
    if category not in CATEGORIES:
        return 'category'
    if bool(row.human_question) != bool(row.human_answer):
        return 'partial_edit'
    if not row.human_question:
        from app.services.staging_text import rebuild_cleaned_text
        if not isinstance(row.conversation_json, list) or not row.conversation_json:
            return 'structure'
        for t in row.conversation_json:
            if not isinstance(t, dict) or type(t.get('msg_id')) is not int or t['msg_id'] not in raw:
                return 'unlinked_turn'
            if t.get('role') != ('assistant' if raw[t['msg_id']].is_sender else 'user'):
                return 'speaker_mismatch'
        if row.cleaned_text and row.cleaned_text.strip() != rebuild_cleaned_text(row.conversation_json).strip():
            return 'unmapped_text_edit'
    flags = row.auto_flags or {}
    if not isinstance(flags, dict) or flags.get('sensitive') or flags.get('risks'):
        return 'risk'
    if flags.get('assessment') and not isinstance(flags['assessment'], dict):
        return 'risk'
    candidate = example(row, min_score)
    if isinstance(candidate, str):
        return candidate
    aliases = {row.session_id} | {r.sender_name for r in raw.values() if r.sender_name}
    turns = [dict(role='user' if t['from']=='human' else 'assistant', content=t['value'])
             for t in candidate['conversations']]
    try:
        cleaned = clean_turns(turns, aliases)
    except ValueError as exc:
        return str(exc)
    result = as_row(row.id, row.session_id, category, cleaned)
    result.auto_flags, result.auto_quality_score = flags, row.auto_quality_score
    return result


def approved_rows(db, stats, min_score=None):
    from app.models.chat import StagingConversation as Stage, RawChat
    from sqlalchemy.orm import load_only
    last = -1
    while True:
        batch = db.query(Stage).filter(Stage.status=='approved', Stage.id > last).order_by(Stage.id).limit(128).all()
        if not batch:
            break
        last = batch[-1].id
        def sources(row):
            ids = row.source_message_ids
            return ids if isinstance(ids, list) and 0 < len(ids) <= 256 and all(type(i) is int for i in ids) else []
        ids = {i for row in batch for i in sources(row)}
        raw = {r.id: r for r in db.query(RawChat).options(load_only(
            RawChat.id, RawChat.msg_type, RawChat.msg_server_id, RawChat.session_id, RawChat.status,
            RawChat.sender_name, RawChat.is_sender)).filter(RawChat.id.in_(ids))}
        for row in batch:
            linked = {i: raw[i] for i in sources(row) if i in raw}
            checked = checked_stage(row, linked, min_score)
            if isinstance(checked, str):
                stats[checked] += 1
            else:
                stats['eligible'] += 1
                yield checked


def audit(db):
    from app.models.chat import StagingConversation as Stage, RawChat
    from sqlalchemy import func
    states = dict(db.query(Stage.status, func.count(Stage.id)).group_by(Stage.status).all())
    counts = Counter()
    for session, server in db.query(RawChat.session_id, RawChat.msg_server_id).yield_per(1024):
        counts['messages'] += 1
        counts['demo_messages'] += int(demo(session, server))
    for _ in approved_rows(db, counts):
        pass
    return dict(connected=True, **{s: states.get(s,0) for s in ('approved','pending','rejected','modified')},
                **{s: counts[s] for s in ('messages','demo_messages','eligible')},
                excluded={k:v for k,v in counts.items() if k not in ('messages','demo_messages','eligible')})


def fingerprint(row):
    return sha256(json.dumps(row, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def queue(path, src):
    """Never copy raw fields or trust approval flags in imported files."""
    salt = secrets.token_bytes(32)
    records, counts = [], Counter()
    seen = set()
    with src.open(encoding='utf-8-sig') as stream:
        for line in stream:
            try:
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    raise ValueError('structure')
                session = obj.get('session_id')
                if not isinstance(session, str) or not session.strip() or session.strip().endswith('@chatroom'):
                    raise ValueError('not_private')
                session = session.strip()
                if (demo(session, obj.get('msg_server_id')) or obj.get('synthetic') is not False
                        or obj.get('training_allowed') is not True
                        or obj.get('source') != 'customer_chat'):
                    raise ValueError('unconfirmed_origin')
                category = obj.get('category')
                if not isinstance(category, str) or category not in CATEGORIES:
                    raise ValueError('category')
                aliases = obj.get('names', [])
                if not isinstance(aliases, list) or not all(isinstance(a,str) for a in aliases):
                    raise ValueError('invalid_names')
                turns = clean_turns(obj.get('messages'), aliases+[session])
                group = hmac.digest(salt, session.encode(), 'sha256').hex()
                record = dict(group=group, category=category, turns=turns)
                key = fingerprint(record)
                if key in seen:
                    raise ValueError('duplicate')
                records.append(record)
                seen.add(key)
                counts['pending'] += 1
            except json.JSONDecodeError:
                counts['invalid_json'] += 1
            except ValueError as exc:
                counts[str(exc) if re.fullmatch('[a-z_]+', str(exc)) else 'malformed'] += 1
    if records:
        path.mkdir(parents=True, exist_ok=False)
        (path/'masked.json').write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding='utf-8')
    return dict(counts)


def decisions(path):
    log = path/'decisions.jsonl'
    if not log.exists():
        return {}
    result = {}
    for line in log.read_text(encoding='utf-8').splitlines():
        d = json.loads(line)
        if not d.get('reviewer') or not d.get('time') or d.get('decision') not in ('approve','reject'):
            raise ValueError('invalid_decision')
        result[d['digest']] = d['decision']
    return result


def review(path, reviewer):
    import sys
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError('interactive_terminal_required')
    previous = decisions(path)
    for row in json.loads((path/'masked.json').read_bytes()):
        key = fingerprint(row)
        if key in previous:
            continue
        print('\n', key[:12], row['category'])
        for turn in row['turns']:
            print(turn['role'], turn['content'])
        answer = input('核实真实来源、训练授权、脱敏完整、事实正确后输入 approve，通过不了输入 reject，回车跳过，q 退出 > ').strip()
        if answer == 'q':
            break
        if answer not in ('approve','reject'):
            continue
        d = dict(digest=key, reviewer=reviewer, decision=answer, time=datetime.now(timezone.utc).isoformat())
        with (path/'decisions.jsonl').open('a', encoding='utf-8') as out:
            out.write(json.dumps(d)+'\n')
    return dict(Counter(decisions(path).values()))


def reviewed_rows(path):
    log = decisions(path)
    for i, row in enumerate(json.loads((path/'masked.json').read_bytes()), 1):
        if log.get(fingerprint(row)) != 'approve':
            continue
        if (not re.fullmatch('[a-f0-9]{64}', row['group']) or row['category'] not in CATEGORIES
                or clean_turns(row['turns']) != row['turns']):
            raise ValueError('invalid_reviewed_record')
        yield as_row(i, row['group'], row['category'], row['turns'])


def main():
    p = argparse.ArgumentParser()
    commands = p.add_subparsers(dest='cmd', required=True)
    commands.add_parser('audit')
    for cmd in ('queue','review','export'):
        sub = commands.add_parser(cmd)
        sub.add_argument('batch', type=name)
        if cmd == 'queue':
            sub.add_argument('source', type=Path)
        if cmd == 'review':
            sub.add_argument('reviewer', type=name)
        if cmd == 'export':
            sub.add_argument('dataset', type=name)
    args = p.parse_args()
    configure()
    if args.cmd == 'audit':
        os.chdir(PROJECT/'backend')
        from app.config import get_settings
        from scripts.evaluate_retrieval import readonly_snapshot
        from sqlalchemy.exc import SQLAlchemyError
        try:
            with readonly_snapshot(get_settings().database_url) as db:
                result = audit(db)
        except SQLAlchemyError:
            raise SystemExit('数据库连接或表结构异常，请运行 scripts/check-sales-db.ps1 检查原容器。') from None
        dest = ROOT/'experiments'/'provenance'
        dest.mkdir(parents=True, exist_ok=True)
        result['checked_at'] = datetime.now(timezone.utc).isoformat()
        (dest/'audit.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    else:
        path = ROOT/'review'/args.batch
        if args.cmd == 'queue':
            result = queue(path, args.source)
        elif args.cmd == 'review':
            result = review(path, args.reviewer)
        else:
            from app.services.sft_data import save_dataset
            result = save_dataset(ROOT/'datasets'/args.dataset, reviewed_rows(path))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
