"""离线初筛。优先选择客户最后明确表达的业务意图。"""
import re

INTENTS = {
    'refund': r'退款|退钱|退费|退差价',
    'aftersale': r'售后|退换|退货|能退|换货|保修|维修|补发|破损|坏了',
    'crossborder': r'跨境|关税|海关|清关|保税仓',
    'repurchase': r'复购|回购|再买|老客户|续费|会员',
    'review': r'好评|差评|晒单|评价',
    'logistics': r'物流|快递|发货|到货|运费|包邮|签收|订单|催单|地址|下单',
    'price': r'价格|价钱|多少钱|多钱|报价|优惠|便宜|折扣|打折|贵|满减|领券|活动',
    'product': r'商品|产品|规格|尺码|颜色|参数|材质|成分|功效|保质期|适合|正品|有货|型号',
    'knowledge': r'怎么使用|用法|使用方法|操作步骤|教程|怎么安装',
}


def classify_turns(turns):
    for turn in reversed(turns):
        if turn['role'] == 'user':
            for category, pattern in INTENTS.items():
                if re.search(pattern, turn['content']):
                    return category
    return 'qa'


def answered(turns):
    seen_user = False
    for turn in turns:
        if turn['role'] == 'user':
            seen_user = True
        elif seen_user and turn['role'] == 'assistant':
            return True
    return False


def rule_score(turns):
    # 无模型时只衡量结构和信息量，不对事实准确性打分。
    if not answered(turns):
        return 2.0
    return float(5 + (len(turns) >= 4) + (sum(len(t['content']) for t in turns) >= 100))
