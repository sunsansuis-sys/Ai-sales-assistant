"""Bounded query rewriting. Never append conversation transcripts to a provider request."""
import re

from app.services.filter import get_data_filter
from app.services.lexical import tokens
from app.services.rerank import product_codes

TOPICS = {
    '退货': '退货|退掉|退换|退回去|寄回|能退(?!款|差)|可以退(?!款|差)',
    '快充': '快充|充电快',
    '接口': '接口|插头',
    '分期': '分期',
    '货到付款': '货到付款|到付货款|收货时付款',
    '发货地': '发货仓|仓库位于|仓库在哪|从哪.{0,5}发货|哪儿的仓|哪里发货|哪个城市发货',
    '停车': '停车',
    '优惠券': '优惠券|店铺券|折扣券',
    '积分': '积分',
    '地址': '地址|改址|寄回哪里|寄到哪|退到哪',
    '物流': '物流|快递单号|运输轨迹|快递轨迹',
    '关税': '关税|税费|进口税',
    '破损': '破损|损坏|破了|碎了|压坏|包装破裂',
    '签收异常': '签收异常|(?:没拿到|没收到|未收到).{0,12}签|签(?:收|了).{0,12}(?:没拿到|没收到|未收到)',
    '价保': '价保|保价|差价|退差额|降价',
    '取消订单': '取消订单|取消下单|撤单|取消购买|能撤吗|撤销订单',
    '补寄': '补寄|漏发|少发|少件|补发|少了.{0,8}再寄',
    '清关': '清关|通关',
    '自提': '自提|门店取',
    '退款': '退款|退钱|钱.*到账|原路退回|退回原卡|退款审核',
    '运费': '运费|邮费|包邮|邮资|快递费|寄回.{0,5}钱谁|谁掏.{0,3}邮',
    '发货': '发货|发出|发走|几时发|什么时候发|多久发|能寄出|多久能发|当天.{0,3}寄(?!回)',
    '到货': '到货|送达|几天到(?!账)|多久到(?!账)|什么时候到',
    '保修': '保修|质保|保多久|免费修|售后.{0,4}几年',
    '价格': '价格|售价|多少钱|怎么卖|标价|报价|会员价|花多少|价钱',
    '重量': '重量|净重|毛重|有多重|重多少|多少克|几克|几公斤|沉不沉|多沉',
    '库存': '库存|有货|现货|缺货',
    '换货': '换货|调换',
    '发票': '发票|开票|电子票|纸质票|票据',
}
FOLLOW = re.compile(r'^(?:那|这款|这台|这个|这种|它|该款|还要|多久|几天|谁出|多少钱|能退|怎么操作)|呢[?？!！。]*$')
RESET = re.compile(r'换个话题|另一个问题|换个商品|换个产品|另外一款|换一款|其他商品|不说这个|重新开始')


def topics(text):
    found = [name for name, pattern in TOPICS.items() if re.search(pattern, text)]
    if '到货' in found and '到账' in text and '到货' not in text:
        found.remove('到货')
    if '签收异常' in found and '到货' in found:
        found.remove('到货')
    return found


def rewrite(question, history=None, previous_question=None):
    mask = get_data_filter().desensitize
    current = mask(question)
    current = re.sub(r'^(?:麻烦|请|劳驾)(?:您)?(?:帮我)?(?:说明|介绍|解释|说|查|看|确认)(?:一下|下)?[，,：:]\s*','',current) or current
    original = product_codes(tokens(current))
    intent = topics(current)
    additions = [key for key in intent if key not in current]
    info = {}
    if not original and re.search('那款|前者|后者|另一款', current) and history:
        if len(product_codes(tokens(mask(history[-1])))) > 1:
            return current, {'ambiguous_model': True}
    follow = len(current) <= 48 and FOLLOW.search(current) and not RESET.search(current)
    # Only a genuinely elliptical question borrows a topic. A new attribute must stand alone.
    elliptical = re.fullmatch(r'(?:那|这款|它|这个|这台)?(?:[a-zA-Z0-9._/ -]+|多久|几天|谁出|怎么操作|具体点|具体呢|怎么申请)?(?:呢|吗)?[?？!！。]*',current)
    if follow:
        prior = history if history is not None else ([previous_question] if previous_question else [])
        for distance, raw in enumerate(reversed(prior[-6:]), 1):
            prior_text = mask(raw)
            codes = product_codes(tokens(prior_text))
            prior_intent = topics(prior_text)
            if intent == ['运费'] and '退货' in prior_intent:
                additions.append('退货')
                intent.append('退货')
                info['inherited_topics'] = ['退货']
            if not intent and prior_intent and elliptical:
                intent = prior_intent
                additions.extend(intent)
                info['inherited_topics'] = intent
            if codes:
                if not original:
                    if len(codes) > 1:
                        info['ambiguous_model'] = True
                    else:
                        info['inherited_model'] = next(iter(codes))
                        info['model_distance'] = distance
                        additions.insert(0, info['inherited_model'])
                break
            if RESET.search(prior_text) or not (FOLLOW.search(prior_text) or prior_intent and len(prior_text) <= 12):
                break
    if additions:
        info['rewrite_terms'] = list(dict.fromkeys(additions))
    return ' '.join([*info.get('rewrite_terms', []), current]), info
