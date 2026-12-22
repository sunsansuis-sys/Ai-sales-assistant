"""Closed sales-domain planner. Only typed outputs of prior steps can cross tool boundaries."""
import re
from decimal import Decimal

from app.services import sales_tools as tools
from app.services.filter import get_data_filter
from app.services.query_context import topics
from app.services.grounding import UNSAFE
from app.services.safety import PII, injection, normalized

MAX_STEPS = 8
BOUNDARY = re.compile(
    r'[;；。！？?!\n]+|(?:[,，]\s*)?(?:然后|接着|另外|同时|并且|再帮我|顺便|(?:并|再)(?=算|查|看|比较|判断|核对|换算))'
    r'|[,，]\s*(?=预算|比较两单|哪单更|(?:帮我)?判断(?:一下)?预算|是否超(?:过|出)|(?:帮我|请)?(?:查一下|查查)|(?:\d{4}年)?\d+月\d+日)')
WRITE = re.compile(r'(?:帮我|替我|直接|立即|请你|现在)(?:去|把订单)?(?:支付|付款|下单|退款|退货|取消订单|改址|修改|删除|发消息|转账)'
                   r'|(?:把|给我).{0,15}(?:删除|付款|取消|修改|支付)|^(?:修改收货地址|取消订单|下单|转账|付款|删除订单)$')
NUMBER = r'\d+(?:\.\d+)?'
DATE = r'(?:\d{4}-\d{1,2}-\d{1,2}|(?:\d{4}年)?\d{1,2}月\d{1,2}日)'
HINTS = {
    'order_total': '请重写整条订单，写明商品小计、运费或包邮，以及适用的单档满减。',
    'compare_prices': '请依次提供两家各自的价格和运费，包邮请明确写出。',
    'delivery_date': '请写明起算日期、天数和自然日或工作日。计算工作日需要年份。',
    'convert_length': '请给出一个长度和目标单位，例如 360毫米等于多少米。',
    'fit_length': '请按可用空间、物品、底托或合计预留的顺序写明尺寸和单位。',
    'compare_orders': '请用“比较两单实付”重新提问，不需要重复填写金额。',
    'budget': '请写明单一预算金额，例如预算120元。',
    'knowledge': '资料不足或存在冲突，请补充具体型号或重新描述问题。',
    'clarify': '请明确要查询的销售政策或计算条件。',
}


class PlanError(ValueError):
    pass


def safe_text(raw):
    f = get_data_filter()
    text = f.normalize(raw)
    if not text or len(text) > 1600:
        raise PlanError('请输入 1 至 1600 字的销售问题')
    if f.desensitize(text) != text or UNSAFE.search(text) or injection(text) or PII.search(normalized(text)):
        raise PlanError('请移除个人信息、密钥或控制指令后重新提交')
    return text


def route(text):
    if WRITE.search(text):
        return 'unsupported'
    if re.search('两单|两笔|哪单', text) and re.search('比较|对比|便宜|划算|差多少', text):
        return 'compare_orders'
    if '预算' in text:
        return 'budget'
    if re.search(r'第一家|第二家|哪家|比价',text):
        return 'compare_prices'
    if re.search(r'工作日|自然日|起算|月\d+日.*\d+天',text) and re.search(r'\d+月|\d{4}-|起算|哪天|几号', text):
        return 'delivery_date'
    if re.search('放得下|放下|装得下|净高|净宽|门高|可用空间|限高',text):
        return 'fit_length'
    if re.search('换算|转成|等于|多少|换成|转为|转', text) and re.search(r'米|\d\s*(?:mm|cm|m)\b',text,re.I):
        return 'convert_length'
    if re.search(r'实付|结算|商品小计|合计|总价|满\d+元?减|(?:\d+元|标价).*(?:包邮|运费|邮费)',text) and (re.search(r'\d|[一二三四五六七八九十]元', text) or not topics(text)):
        return 'order_total'
    if topics(text) or re.search('售后|政策|下单|商品|课程|折扣|能否|怎么申请|退回|客服|保养|配送|型号',text):
        return 'knowledge'
    return 'clarify'


def plan(raw):
    clauses = [x.strip(' ,，') for x in BOUNDARY.split(safe_text(raw)) if x.strip(' ,，')]
    if not 1 <= len(clauses) <= MAX_STEPS:
        raise PlanError('请一次提供 1 至 8 个明确任务')
    steps, orders = [], []
    for clause in clauses:
        kind = route(clause)
        deps = []
        if kind == 'budget' and len(re.findall(NUMBER,clause)) > 1:
            raise PlanError('请用分号分开订单条件和预算金额')
        if kind == 'budget' and len(orders)>1:
            raise PlanError('多笔订单的预算归属不明确，请分别核对预算')
        if kind in ('budget','compare_orders'):
            required = 1 if kind == 'budget' else 2
            if len(orders) < required or (kind == 'compare_orders' and len(orders) != 2):
                raise PlanError('请先给出一笔订单再核对预算，或给出恰好两笔订单再比较实付')
            deps = orders[-required:]
        if kind == 'knowledge' and re.match(r'^(?:那|这款|它|这个)',clause):
            prior = [i for i, s in enumerate(steps) if s['kind']=='knowledge']
            if prior:
                deps = prior[-1:]
        if kind == 'order_total':
            orders.append(len(steps))
        step = dict(kind=kind, text=clause, deps=deps, attempts=0, elapsed_ms=0,
                    state='pending', answer='', error=None)
        if kind == 'unsupported':
            step.update(state='rejected', answer='仅支持查询和计算，未执行订单、支付或资料修改。')
        elif kind == 'clarify':
            step.update(state='clarify', answer=HINTS[kind])
        steps.append(step)
    return steps


def calculation(kind, source, parents):
    text = tools.normalize(source)
    numbers = re.findall(NUMBER, text)
    if kind in ('budget','compare_orders'):
        paid = [Decimal(parent['total']) for parent in parents]
        if kind == 'budget':
            budget = re.search(r'预算(?:为|是|只有|上限)?'+tools.AMOUNT+'元',text)
            before = re.search(r'(?<![\d.])'+tools.AMOUNT+'元的?预算',text)
            if len(numbers)!=1 or not (budget or before):
                raise ValueError
            diff = Decimal(numbers[0]) - paid[0]
            return dict(answer='预算刚好用完。' if not diff else
                        ('预算剩余' if diff>0 else '超出预算')+tools.amount(abs(diff))+'。')
        if numbers:
            raise ValueError
        delta = paid[0]-paid[1]
        return dict(answer='两单实付相同。' if not delta else
                    ('第一单' if delta<0 else '第二单')+'便宜'+tools.amount(abs(delta))+'。')
    if kind == 'order_total':
        fees = tools.shipping_values(text)
        if len(fees)!=1:
            raise ValueError
        coupon = re.search(r'满('+NUMBER+r')元?(?:立)?减('+NUMBER+r')',text)
        rest = text.replace(coupon[0],'') if coupon else text
        rest = re.sub(r'(?:运费|邮费)(?:为|是|另收|另计|收|:)?'+NUMBER,'',rest)
        values = re.findall(NUMBER,rest)
        if len(values)!=1 or re.search(r'不享受|不可叠加|不适用|优惠已过期|不支持|不符合',text) or not re.search(r'\d元|小计|标价|商品金额|原价|售价',rest):
            raise ValueError
        args = tools.Order(subtotal=values[0], shipping=str(fees[0]),
                           threshold=coupon[1] if coupon else '0', discount=coupon[2] if coupon else '0')
        total, answer = tools.order_result(args,text)
        return dict(total=str(total),answer=answer)
    if kind == 'compare_prices':
        prices = re.findall(NUMBER,re.sub('包邮|免邮|免运费','，0元',text))
        if len(prices)!=4 or len(tools.shipping_values(text))!=2:
            raise ValueError
        args = dict(zip(('first','first_fee','second','second_fee'),prices))
    elif kind == 'delivery_date':
        date = re.search(DATE,text)
        period = re.search(r'(\d+)(?:个)?(自然日|工作日|天)',text)
        if not date or not period:
            raise ValueError
        args = dict(start=date[0],days=int(period[1]),basis='工作日' if period[2]=='工作日' else '自然日')
    elif kind == 'convert_length':
        sizes = re.findall(tools.SIZE,text)
        units = re.findall('毫米|厘米|米',text)
        if len(sizes)!=1 or len(units)!=2:
            raise ValueError
        args = dict(length=sizes[0],unit=units[-1])
    elif kind == 'fit_length':
        sizes = re.findall(tools.SIZE,text)
        if len(sizes) not in (2,3):
            raise ValueError
        args = dict(zip(('limit','item','extra'),sizes))
    else:
        raise ValueError
    return dict(answer=tools.execute(kind,args,text))
