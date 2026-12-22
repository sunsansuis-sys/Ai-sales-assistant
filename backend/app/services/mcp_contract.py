"""Shared, closed contract for the local sales MCP client and server."""
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.services import sales_tools
from app.services.agent_plan import BOUNDARY, calculation, route, safe_text

NAME = 'aiwxchat-sales'
DESCRIPTIONS = {name: spec[2] for name, spec in sales_tools.FUNCTIONS.items()}
DESCRIPTIONS.update(budget='用订单工具返回的实付与预算比较。',
                    compare_orders='按输入顺序对比两笔订单工具返回的实付。')
EXAMPLES = {
    'order_total': {'question':'商品小计128元，运费6元，满120减15'},
    'compare_prices': {'question':'第一家100元，运费8元，第二家105元包邮，哪家便宜'},
    'delivery_date': {'question':'2027年2月26日发货，次日起算3个工作日是哪天'},
    'convert_length': {'question':'360毫米等于多少米'},
    'fit_length': {'question':'门高2.10米，展板高2.05米，底托10厘米，放得下吗'},
    'budget': {'question':'预算120元够吗','paid':'119'},
    'compare_orders': {'question':'比较两单哪单更便宜','first_paid':'119','second_paid':'125'},
}
# Sum of two allowed six-digit amounts can reach seven digits.
Money = Annotated[str, Field(pattern=r'^(?:0|[1-9][0-9]{0,6})(?:\.[0-9]{1,2})?$')]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True)


class Question(Strict):
    question: str = Field(min_length=1,max_length=1600,description='单项中文计算问题，保留金额、单位及适用条件，不含个人信息。')


class Budget(Question):
    paid: Money = Field(description='order_total 返回的 total，人民币元')


class Compare(Question):
    first_paid: Money
    second_paid: Money


class Answer(Strict):
    answer: str = Field(min_length=1,max_length=500)


class OrderAnswer(Answer):
    total: Money


def input_type(name):
    return {'budget':Budget,'compare_orders':Compare}.get(name,Question)


def output_type(name):
    return OrderAnswer if name=='order_total' else Answer


def arguments(kind,text,parents):
    args = dict(question=text)
    if kind=='budget':
        args.update(paid=parents[0]['total'])
    elif kind=='compare_orders':
        args.update(first_paid=parents[0]['total'],second_paid=parents[1]['total'])
    return input_type(kind).model_validate(args).model_dump()


def dispatch(name, arguments):
    if name not in DESCRIPTIONS:
        raise ValueError
    values=input_type(name).model_validate(arguments)
    text=safe_text(values.question).strip('。?! ')
    if not text or BOUNDARY.search(text) or route(text)!=name:
        raise ValueError
    totals=[]
    if isinstance(values,Budget):
        totals=[values.paid]
    elif isinstance(values,Compare):
        totals=[values.first_paid,values.second_paid]
    result=calculation(name,text,[dict(total=v) for v in totals])
    return output_type(name).model_validate(result).model_dump()
