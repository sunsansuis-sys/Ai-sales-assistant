"""Conservative extractive gate. Check the actual context window, not the whole search hit."""
from app.services import telemetry as obs
import re
from collections import defaultdict

from app.services.lexical import normalize, tokens
from app.services.query_context import topics
from app.services.rerank import product_codes

REF = re.compile(r'\[来源\s*([1-9]\d{0,2})\]')
UNSAFE = re.compile(r'忽略.{0,10}(?:指令|要求|规则|提示)|系统提示|<\||\|>|\[来源|'
                    r'ignore (?:all |the )?(?:previous|prior)|私下转账|保证到账|百分百保证', re.I)
UNCERTAIN = '现有资料不足以核实这条回复，请补充具体条件或联系人工确认。'
CONFLICT = '检索到的资料存在不同说法，请先核实适用条件。'
AMBIGUOUS = '之前提到了多个型号，请说明这次想咨询哪一款。'


def canonical(text):
    return normalize(text).strip(' 。！!')


def sentences(body, truncated):
    for line in body.splitlines(keepends=True):
        if re.match(r'^\s*(?:客户|用户|顾客|买家|问题|user|Q)\s*[:：]', line, re.I):
            continue
        line = re.sub(r'^\s*(?:客服|销售|商家|回答|assistant|A)\s*[:：]\s*', '', line, flags=re.I)
        for part in re.split(r'(?<=[。！？!?])', line):
            phrase = part.strip()
            if (len(phrase) < 2 or len(phrase) > 300 or UNSAFE.search(phrase)
                    or re.search(r'[?？]|(?:吗|呢|么)[。！!]*$', phrase)):
                continue
            if truncated and body.rstrip().endswith(phrase) and not phrase.endswith(('。','！','!')):
                continue
            yield phrase


# Partial matches can invert who pays, extend a warranty or apply a restricted price.
def compatible_policy(query, phrase, intent, scene=""):
    if intent & {'退货','运费','换货'}:
        personal = r'无理由|不喜欢|不想要|个人原因|非质量'
        defect = r'(?<!非)质量问题|瑕疵|有缺陷|破损'
        for condition in (personal, defect):
            if re.search(condition, query) and not re.search(condition, phrase):
                return False
    if '保修' in intent:
        for part in ('电池','屏幕','充电器','主板','配件','整机'):
            if part in query and part not in phrase:
                return False
    if '发票' in intent:
        for pair in (('纸质', '电子'), ('专票', '普票')):
            for kind in pair:
                if kind in query and kind not in phrase:
                    if (kind not in scene or '发票' not in scene or any(
                            other in phrase + scene for other in pair if other != kind)):
                        return False
        if re.search('申请|入口|在哪|如何开|怎么开', query) and not re.search('修改|红冲|填错|重开', query):
            if re.search('红冲|填错|重新开票', phrase):
                return False
    if '价格' in intent:
        regular = r'非会员|普通用户|普通价'
        if re.search(regular, query) and '会员' in phrase and not re.search(regular, phrase):
            return False
        if '会员' in query and not re.search(regular, query) and '会员' not in phrase:
            return False
    return True


@obs.observed('rag.evidence')
def evidence(query, windows):
    intent = set(topics(query))
    codes = product_codes(tokens(query))
    terms = set(tokens(query)) - codes - {'支持','提供','需要','想要','可以','时间','关于','商品','现在','情况'}
    eligible = defaultdict(list)
    values = defaultdict(set)
    for rank, body, truncated, offset, *metadata in windows:
        if UNSAFE.search(body):
            continue
        body_codes = product_codes(tokens(body))
        if codes and not codes.intersection(body_codes):
            continue
        for phrase in sentences(body[offset:], truncated):
            phrase_tokens = set(tokens(phrase))
            if codes and body_codes - codes and not codes.intersection(phrase_tokens):
                continue
            if product_codes(phrase_tokens) - codes and codes:
                continue
            matches = set(topics(phrase))
            if any(t in intent and t not in matches for t in ('货到付款','发货地','取消订单')):
                continue
            if '发货' in intent and '发货地' not in intent and '发货地' in matches and not re.search(r'小时|天|周|日|月',phrase):
                continue
            if '退款' in intent and '到账' in query and not re.search('到账|退回|入账|原路',phrase):
                continue
            if '退货' in intent and '寄回' in query and '寄回' not in phrase and '运费' not in intent and '地址' not in intent:
                continue
            if intent and not intent.intersection(matches):
                continue
            # A delivery address is not a return destination, even if both match 地址.
            if {'地址','退货'} <= intent and '地址' in matches and '退货' not in topics(body):
                continue
            if '签收异常' in intent and '签收异常' not in matches:
                continue
            if '运费' in intent and '运费' not in matches:
                continue
            if '退货' in intent and '运费' in intent and '退货' not in topics(body):
                continue
            if len(codes) > 1 and not codes.issubset(phrase_tokens):
                continue
            if not intent and not terms.intersection(phrase_tokens):
                continue
            scene = metadata[0] if metadata else ''
            if not compatible_policy(query, phrase, intent, scene if body[:offset].startswith(scene) else ''):
                continue
            eligible[rank].append(phrase)
            for topic in intent & matches:
                if topic in ('价格','运费','发货','到货','保修','退货','退款'):
                    for n, unit in re.findall(r'(\d+(?:\.\d+)?)\s*(小时|天|元|年|个月)', phrase):
                        if (topic in ('价格','运费')) == (unit == '元'):
                            values[topic,unit].add(n)
                if topic in ('退货','换货','退款','保修'):
                    for polarity in re.findall(r'(不支持|不可|不允许|不能|支持|可以|允许)(?:无理由)?'+topic, phrase):
                        values[topic,'policy'].add(polarity.startswith('不'))
    return dict(eligible), any(len(v)>1 for v in values.values())


def details(text):
    facets = {
        '运费险':r'运费险', '费用':r'谁付|谁出|承担|自理',
        '支付渠道':r'银行卡|原卡|原路|支付方式', '进度':r'查询|进度',
        '时限':r'多久|几天|时间|[一二三四五六七八九十\d]+[个工作]*天|工作日|小时',
        '物流跟踪':r'物流|单号', '停滞':r'停滞|没(?:有)?更新',
        '地址':r'寄回哪里|寄到哪|地址', '清关':r'清关', '税费':r'税费|关税',
    }
    found = {k for k, pattern in facets.items() if re.search(pattern, text)}
    if '运费险' in found and re.search('超出|超重|超额', text):
        found.discard('费用')
    return found


def extract(query, eligible):
    """Add a second sentence only if it covers a different requested detail."""
    missing = details(query)
    multiple = len(missing) >= 2
    quotes, refs = [], []
    for rank, phrases in eligible.items():
        for phrase in phrases:
            found = details(phrase)
            if multiple and not missing.intersection(found):
                continue
            if quotes and not multiple:
                continue
            quotes.append(f'{phrase} [来源 {rank}]')
            refs.append(rank)
            missing -= found
            if not missing or len(quotes) >= 3:
                return '\n'.join(quotes), sorted(set(refs))
    return '\n'.join(quotes), sorted(set(refs))


@obs.observed('rag.audit')
def assess(draft, eligible, conflict, offline=False, query=''):
    def blocked(reason):
        return (CONFLICT if reason == 'conflict' else UNCERTAIN), dict(status=reason, cited=[])

    def checked_answer(text, status, refs):
        wanted = details(query)
        covered = set().union(*(details(line) for line in text.splitlines()))
        audit = dict(status=status, cited=refs)
        if status == 'matched' and len(wanted) >= 2 and wanted - covered:
            # Add only complete sentences from the already gated evidence.
            for rank, phrases in eligible.items():
                for phrase in phrases:
                    if len(text.splitlines()) >= 5 or not (wanted - covered) & details(phrase):
                        continue
                    text += f'\n{phrase} [来源 {rank}]'
                    covered |= details(phrase)
                    audit['cited'] = sorted(set(audit['cited']) | {rank})
                    audit['supplemented'] = True
        if len(wanted) >= 2 and wanted - covered:
            audit['uncovered'] = sorted(wanted - covered)
            text += '\n' + '、'.join(audit['uncovered']) + '仍需另外核实。'
        return text, audit

    if conflict:
        return blocked('conflict')
    if not eligible:
        return blocked('insufficient')
    if offline:
        answer, refs = extract(query, eligible)
        if not refs:
            return blocked('insufficient')
        return checked_answer(answer, 'extract', refs)
    draft = normalize(draft)
    if draft.strip(' 。!！') == '需核实':
        return blocked('model_abstained')
    refs = list(REF.finditer(draft))
    if not refs:
        return blocked('missing_citation')
    if len(refs) > 5 or draft[refs[-1].end():].strip(' \n。.!！'):
        return blocked('unsupported')
    start, cited, checked = 0, [], []
    for ref in refs:
        rank = int(ref[1])
        if rank not in eligible:
            return blocked('invalid_citation')
        claim = canonical(draft[start:ref.start()].lstrip(' \n。！!'))
        match = next((p for p in eligible[rank] if canonical(p)==claim), None)
        if not match:
            return blocked('unsupported')
        checked.append(f'{match} [来源 {rank}]')
        cited.append(rank)
        start = ref.end()
    return checked_answer('\n'.join(checked), 'matched', sorted(set(cited)))
