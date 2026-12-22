"""Bounded multi-intent retrieval and per-clause evidence for reviewed media."""
import re
from itertools import zip_longest
from decimal import Decimal

from app.services import grounding
from app.services.lexical import tokens
from app.services.query_context import topics
from app.services.rerank import product_codes

_SEPARATOR = re.compile(r'[，,；;？?。！!、\n]+|以及|同时|另外|还有|并且|和(?=价格|售价|保修|重量|发货|运费|发票)')
_RISK = re.compile(r'审批|打款|赔付|判责|人工客服|争议|直接退款|修改订单|下单支付')
_PRIORITY = ('货到付款','取消订单','发货地','运费','发票','保修','价格','重量','快充','接口','退款','发货','到货','退货','换货')


def split(query, trace):
    if trace.get('ambiguous_model') or _RISK.search(query):
        return []
    query = re.sub(r'^(?:麻烦|请|劳驾)(?:您)?(?:帮我)?(?:说明|介绍|解释|说|查|看|确认)(?:一下|下)?[，,：:]\s*','',query)
    query = re.sub(r'^(?:我看的是|我想咨询|关于)?([a-zA-Z]+[-_]\d+)[,，]\s*',r'\1 ',query)
    parts = [s.strip() for s in _SEPARATOR.split(query) if s.strip()]
    if not 2 <= len(parts) <= 3:
        return []
    codes = product_codes(tokens(query))
    if len(codes) > 1:
        return []
    code = next(iter(codes), trace.get('inherited_model'))
    tasks = []
    for part in parts:
        intent = topics(part)
        if not intent:
            return []  # Never silently discard an unknown condition or instruction.
        label = next((t for t in _PRIORITY if t in intent), intent[0])
        if code and not product_codes(tokens(part)):
            part = code + ' ' + part
        tasks.append((label, part))
    if len({label for label, _ in tasks}) != len(tasks):
        return []
    return tasks


def _check(label, part, windows):
    eligible, conflict = grounding.evidence(part, windows)
    # Require the primary topic; a secondary match such as "退货" alone
    # cannot establish who pays postage. Compare only like quantities.
    kept = {}
    values = set()
    units = {'价格': '元', '重量': '克|千克|公斤', '发货': '小时|天', '保修': '年|个月'}
    for rank, phrases in eligible.items():
        for phrase in phrases:
            if label not in topics(phrase):
                continue
            if label == '运费' and '运费险' not in part and '运费险' in phrase and '退货运费' not in phrase:
                continue
            kept.setdefault(rank, []).append(phrase)
            if label in units:
                numbers = re.findall(r'(\d+(?:\.\d+)?)\s*(' + units[label] + ')', phrase)
                if len(numbers) == 1:
                    n, unit = numbers[0]
                    values.add(Decimal(n) * {'天':24, '年':12, '千克':1000, '公斤':1000}.get(unit, 1))
            if label == '运费':
                payers = re.findall(r'(商家|卖家|买家|客户|消费者)(?:自行)?(?:承担|支付|负责)', phrase)
                if len(payers) == 1:
                    values.add('seller' if payers[0] in ('商家','卖家') else 'buyer')
    return kept, conflict or len(values) > 1


def ambiguous(query, windows, eligible):
    if product_codes(tokens(query)):
        return False
    codes = {code for rank, body, *_ in windows if rank in eligible
             for code in product_codes(tokens(body))}
    return len(codes) > 1


def candidates(tasks, original, trace, search, limit, local=False):
    """Interleave validated hits before distractors. Preserve the global source budget."""
    groups = []
    results = []
    for label, part in tasks:
        docs, info = search(part)
        results.append(docs)
        trace['elapsed_ms'] = round(trace.get('elapsed_ms', 0) + info.get('elapsed_ms', 0), 2)
        for warning in info['warnings']:
            if warning not in trace['warnings']:
                trace['warnings'].append(warning)
    if not any(d.get('media') for docs in [original, *results] for d in docs) and not local:
        return original
    trace['subqueries'] = []
    for (label, part), docs in zip(tasks, results):
        pool = {(d['type'], d['id']): d for d in [*docs, *original]}
        items = list(pool.values())
        windows = [(i, d['text'], False, d.get('header_chars', 0), d.get('verified_scene', ''))
                   for i, d in enumerate(items)]
        eligible, conflict = _check(label, part, windows)
        groups.append([items[i] for i in eligible])
        trace['subqueries'].append(dict(topic=label, eligible=len(eligible), conflict=conflict))
    merged = {}
    for batch in zip_longest(*groups):
        for doc in batch:
            if doc:
                merged.setdefault((doc['type'], doc['id']), doc)
    for doc in original:
        merged.setdefault((doc['type'], doc['id']), doc)
    selected = list(merged.values())[:limit]
    trace['returned'] = len(selected)
    return selected


def collect(tasks, windows, subqueries):
    parts = []
    combined = {}
    for (label, query), info in zip(tasks, subqueries):
        eligible, conflict = _check(label, query, windows)
        if conflict or info['conflict']:
            return [], {}, True
        parts.append((label, eligible))
        for rank, lines in eligible.items():
            combined[rank] = list(dict.fromkeys(combined.get(rank, []) + lines))
    return parts, combined, False


def compose(parts, selected=None):
    """Keep one exact quote per clause. Supplement only after an explicit answer decision."""
    lines, cited, coverage, missing = [], set(), [], []
    supplemented = False
    for label, eligible in parts:
        options = [(rank, phrase) for rank, phrases in eligible.items() for phrase in phrases]
        chosen = next((pair for pair in options if selected and pair in selected), None)
        if chosen is None and options:
            chosen = options[0]
            supplemented |= selected is not None
        if not chosen:
            missing.append(label)
            coverage.append(dict(topic=label, cited=[]))
            continue
        rank, phrase = chosen
        lines.append(f'{phrase} [来源 {rank}]')
        cited.add(rank)
        coverage.append(dict(topic=label, cited=[rank]))
    audit = dict(status=('matched' if selected is not None else 'extract') if cited else 'insufficient',
                 decision='answer' if cited else 'clarify', cited=sorted(cited), coverage=coverage)
    if supplemented:
        audit['supplemented'] = True
    if missing:
        audit['uncovered'] = missing
        lines.append('、'.join(missing) + '仍需另外核实。')
    return '\n'.join(dict.fromkeys(lines)) if cited else grounding.UNCERTAIN, audit
