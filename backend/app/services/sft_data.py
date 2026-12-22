"""Prepare private, reproducible ShareGPT splits from reviewed records."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random
import re

from app.services.duplicate_audit import audit_duplicates
from app.services.filter import get_data_filter

SYSTEM = '你是电商售前和售后客服。简洁回答客户的问题，缺少依据时先核实，不编造商品参数、价格、库存或承诺。'


def _turns(row):
    if row.human_question or row.human_answer:
        return [dict(role='user', content=row.human_question or row.auto_question),
                dict(role='assistant', content=row.human_answer or row.auto_answer)]
    turns = row.conversation_json
    if isinstance(turns, str):
        try:
            turns = json.loads(turns)
        except ValueError:
            return None
    return turns


def example(row, min_score):
    if row.status != 'approved' or not row.session_id or row.session_id.endswith('@chatroom'):
        return 'not_approved_private'
    category = row.human_category or row.auto_category
    if category in ('junk', 'casual'):
        return 'category'
    flags = row.auto_flags or {}
    assessment = flags.get('assessment') or {}
    if assessment.get('risks') or assessment.get('tier') in ('failed', 'exclude'):
        return 'risk'
    if min_score is not None and (flags.get('score_source') != 'llm' or
                                  row.auto_quality_score is None or row.auto_quality_score < min_score):
        return 'quality'
    turns = _turns(row)
    if not isinstance(turns, list) or not turns or len(turns) % 2:
        return 'structure'
    messages = []
    for i, turn in enumerate(turns):
        expected = 'assistant' if i % 2 else 'user'
        if not isinstance(turn, dict) or turn.get('role') != expected:
            return 'structure'
        raw = turn.get('content')
        if not isinstance(raw, str):
            return 'structure'
        content = get_data_filter().desensitize(raw).strip()
        if not content or '<|' in content or '|>' in content:
            return 'invalid_content'
        messages.append({'from': 'gpt' if i % 2 else 'human', 'value': content})
    return dict(system=SYSTEM, conversations=messages)


def _norm(text):
    return re.sub(r'[\s，。！？!?,.]+', '', text.casefold())


def split_samples(rows, seed=42, min_score=None):
    """Group by session and linked questions BEFORE deduplication to prevent leakage."""
    parent, samples, origins, questions, pairs = {}, {}, {}, {}, {}
    rejected = Counter()

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def link(a, b):
        parent[find(a)] = find(b)

    for row in rows:
        record = example(row, min_score)
        if isinstance(record, str):
            rejected[record] += 1
            continue
        i = row.id
        parent[i] = i
        link(i, origins.setdefault(row.session_id, i))
        turns = record['conversations']
        question = '\n'.join(_norm(m['value']) for m in turns[::2])
        if not question:
            rejected['empty_question'] += 1
            continue
        questions[i] = question
        pairs[i] = '\n'.join(_norm(m['value']) for m in turns)
        samples[i] = record

    for match in audit_duplicates(sorted(questions.items())):
        link(match['id'], match['compare_with'])
    for match in audit_duplicates(sorted(pairs.items())):
        link(match['id'], match['compare_with'])
        if match['method'] == 'exact':
            samples.pop(match['id'], None)
            rejected['duplicate'] += 1

    groups = defaultdict(list)
    for i in sorted(samples):
        groups[find(i)].append(samples[i])
    blocks = list(groups.values())
    if len(blocks) < 3:
        raise ValueError('至少需要三个互相独立的会话组才能划分训练、验证和测试集。')
    random.Random(seed).shuffle(blocks)
    blocks.sort(key=len, reverse=True)
    splits = {name: [] for name in ('train', 'validation', 'test')}
    target = dict(train=.8, validation=.1, test=.1)
    for index, block in enumerate(blocks):
        empty = [name for name in splits if not splits[name]]
        options = empty if len(blocks) - index == len(empty) else splits
        name = max(options, key=lambda s: len(samples) * target[s] - len(splits[s]))
        if index == 0:
            name = 'train'
        splits[name].extend(block)
    return splits, dict(seed=seed, independent_groups=len(groups), rejected=dict(rejected),
                        min_model_score=min_score, counts={name: len(rows) for name, rows in splits.items()})


def save_dataset(path: Path, rows, *, synthetic=False, seed=42, min_score=None):
    splits, report = split_samples(rows, seed, min_score)
    path.mkdir(parents=True, exist_ok=False)
    report.update(synthetic=synthetic, files={})
    catalog = {}
    for name, samples in splits.items():
        file = path / (name + '.jsonl')
        payload = ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in samples).encode()
        file.write_bytes(payload)
        report['files'][file.name] = hashlib.sha256(payload).hexdigest()
        if name != 'test':
            catalog[name] = dict(file_name=file.name, formatting='sharegpt',
                                 columns=dict(messages='conversations', system='system'))
    for name, obj in [('dataset_info', catalog), ('manifest', report)]:
        file = path / (name + '.json')
        file.write_bytes(json.dumps(obj, ensure_ascii=False, indent=2).encode())
        if name == 'dataset_info':
            report['files'][file.name] = hashlib.sha256(file.read_bytes()).hexdigest()
    return report
