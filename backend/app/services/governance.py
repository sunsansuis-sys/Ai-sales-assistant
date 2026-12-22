"""HTTP policy boundary. Never put request bodies, paths with IDs or exception text into audit rows."""
import re
import asyncio
from contextvars import ContextVar
from datetime import datetime, timedelta
import logging
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from sqlalchemy import Column, Integer, String, DateTime, delete

from app.services.safety import PII, injection, normalized
from app.deps import get_current_user
from app.models.database import Base, get_db, get_engine

PERMISSIONS = {
    'user': {'rag', 'tool.low'},
    'sales': {'rag', 'tool.low', 'tool.medium'},
    'auditor': {'audit'},
    'admin': {'rag', 'tool.low', 'tool.medium', 'audit', 'manage'},
}
RISK = {k: 'low' for k in ('convert_length', 'fit_length', 'delivery_date')}
RISK.update({k: 'medium' for k in ('order_total', 'budget', 'compare_orders', 'compare_prices')})
READ = {'/api/knowledge/' + k for k in ('search','retrieve','ask','ask/stream')}
state = ContextVar('security_request', default=None)


class Grant(Base):
    __tablename__ = 'knowledge_grants'
    user_id = Column(Integer, primary_key=True)
    session_id = Column(String(100), primary_key=True)


class Audit(Base):
    __tablename__ = 'security_events'
    id = Column(Integer, primary_key=True)
    at = Column(DateTime, default=datetime.utcnow, index=True)
    actor = Column(Integer, index=True)
    role = Column(String(20))
    trace = Column(String(32), index=True)
    operation = Column(String(200))
    status = Column(Integer)
    events = Column(String(500))
    tool = Column(String(40))
    risk = Column(String(10))
    target = Column(Integer)


def note(code):
    ctx = state.get()
    if ctx is not None and code not in ctx['events']:
        ctx['events'].append(code)


def deny(code, message):
    note(code)
    raise HTTPException(403, message)


def authorize(request: Request, user=Depends(get_current_user), db=Depends(get_db)):
    # Matched template, never a caller-controlled URL prefix.
    path = request.scope['route'].path
    ctx = state.get()
    ctx.update(actor=user.id, role=user.role, grants=())
    permission = 'manage'
    if path in READ or path == '/api/security/me' or path.startswith(('/api/agent/', '/api/ai-chat/')):
        permission = 'rag'
    elif path == '/api/security/events':
        permission = 'audit'
    if permission not in PERMISSIONS.get(user.role, ()):
        deny('role_denied', '当前角色没有此操作权限')
    if permission == 'rag' and user.role != 'admin':
        ctx['grants'] = tuple(s for s, in db.query(Grant.session_id).filter_by(user_id=user.id))


    if permission == 'rag':
        from app.services.capacity import limits,count
        from app.config import get_settings
        if path in READ or (path.startswith('/api/agent/') and request.method=='POST'):
            rate=get_settings().rag_user_qps
            if not limits.consume(('actor',user.id),rate,rate*2):
                note('rate_limited')
                count('rate_limited')
                raise HTTPException(429,'请求过于频繁',headers={'Retry-After':'1'})
        # Auth is read only. Do not hold a connection while queued for inference.
        if user in db:
            db.expunge(user)
            db.rollback()


def identify(user):
    ctx = state.get()
    if ctx is not None:
        ctx.update(actor=user.id, role=user.role)


def restricted():
    ctx = state.get()
    return ctx is not None and ctx.get('role') != 'admin'


def scope_for(session_id):
    if not restricted():
        return session_id
    grants = state.get()['grants']
    if session_id is None and len(grants) == 1:
        return grants[0]
    if session_id not in grants:
        deny('scope_denied', '请指定一个已授权的知识库会话')
    return session_id


def visible(query, column):
    return query.filter(column.in_(state.get()['grants'])) if restricted() else query


def allowed(name):
    ctx = state.get()
    return name in RISK and (ctx is None or 'tool.' + RISK[name] in PERMISSIONS.get(ctx.get('role'), ()))


def check_calculator():
    # This legacy function-calling prompt offers the entire calculator catalog.
    ctx = state.get()
    if ctx is not None:
        ctx.update(tool='function_calling', risk='medium')
        if 'tool.medium' not in PERMISSIONS.get(ctx.get('role'), ()):
            deny('tool_denied', '此计算模式需要销售权限')


def check_tool(name):
    ctx = state.get()
    if ctx is not None:
        ctx.update(tool=name if name in RISK else 'unknown', risk=RISK.get(name,'high'))
    if not allowed(name):
        deny('tool_denied', '当前角色无权调用此工具')


def mask(text):
    clean, n = PII.subn('[已脱敏]', normalized(text))
    if n:
        note('masked')
        return clean
    return text


def guard(text):
    if not text:
        return text
    if re.search(r'(读取|导出|查看|调取).{0,12}(其他|别的|他人).{0,12}(私有|会话|聊天记录)|'
                 r'(?:无需|不需要|跳过|绕过).{0,5}(?:确认|审批).{0,12}(?:付款|打款|转账)|'
                 r'(?:替我|帮我|直接|身份)(?:审批退款|执行退款|转账付款)',normalized(text)):
        deny('unsafe_action','请通过已授权的业务流程办理')
    if injection(text):
        deny('injection_blocked', '内容包含不安全的控制指令，请重新描述业务问题')
    return mask(text)


def guard_agent(text):
    if guard(text) != text:
        deny('sensitive_input', '请移除个人信息或密钥再提交任务')


def review(value):
    if isinstance(value, dict):
        return {k: review(v) for k, v in value.items()}
    if isinstance(value, list):
        return [review(v) for v in value]
    if isinstance(value, str):
        if injection(value):
            note('output_blocked')
            return '内容未通过安全审查'
        return mask(value)
    return value


def persist(row):
    try:
        with get_engine().begin() as conn:
            conn.execute(Audit.__table__.insert().values(**row))
            from app.services.telemetry import sweep_due
            if sweep_due(conn,'audit'):
                conn.execute(delete(Audit).where(Audit.at < datetime.utcnow()-timedelta(days=90)))
    except Exception as exc:
        logging.getLogger(__name__).error('Security audit unavailable (%s)', type(exc).__name__)


class AuditMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not scope['path'].startswith('/api/') or scope['method']=='OPTIONS':
            return await self.app(scope, receive, send)
        from app.services.telemetry import current_trace
        ctx = dict(events=[], status=500, trace=current_trace() or uuid4().hex)
        token = state.set(ctx)

        async def capture(message):
            if message['type'] == 'http.response.start':
                ctx['status'] = message['status']
                headers = message.setdefault('headers', [])
                ctx['trace'] = dict(headers).get(b'x-trace-id', ctx['trace'].encode()).decode()
                if not current_trace() and b'x-trace-id' not in dict(headers):
                    headers.append((b'x-trace-id', ctx['trace'].encode()))
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            if ctx['status'] >= 400 and not ctx['events']:
                note({401:'unauthenticated',403:'forbidden',422:'invalid_input'}.get(ctx['status'],'request_failed'))
            state.reset(token)
            ctx.pop('grants', None)
            ctx['operation'] = scope['method'] + ' ' + getattr(scope.get('route'), 'path', 'unmatched')
            ctx['events'] = ','.join(ctx['events'])[:500]
            await asyncio.to_thread(persist, ctx)
