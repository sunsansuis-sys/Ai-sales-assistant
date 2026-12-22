"""User-owned, revisioned sales workflows. One bounded, read-only operation per advance."""
from app.services import governance as policy
from app.services import telemetry as obs, mcp_client
from app.services.mcp_contract import arguments, DESCRIPTIONS
from app.config import get_settings
from collections import Counter
from copy import deepcopy
from math import ceil
import time
from uuid import uuid4

from sqlalchemy import update

from app.models.agent import AgentRun
from app.services.agent_plan import BOUNDARY, HINTS, PlanError, calculation, plan, route, safe_text
from app.services.rag import RAGService

LEASE = 300
MAX_ATTEMPTS = 4


class Conflict(Exception):
    pass


def next_step(steps):
    return next((i for i,s in enumerate(steps) if s['state']=='pending'
                 and all(steps[j]['state']=='done' for j in s['deps'])),None)


def state_for(steps):
    if next_step(steps) is not None:
        return 'ready'
    if all(s['state']=='done' for s in steps):
        return 'completed'
    if any(s['state'] in ('failed','clarify') and s['attempts']<MAX_ATTEMPTS for s in steps):
        return 'waiting'
    return 'partial' if any(s['state']=='done' for s in steps) else 'stopped'


def create(db, owner, text, session_id=None, tool_mode='local'):
    if tool_mode not in ('local','mcp','auto'):
        raise PlanError('计算方式无效')
    if tool_mode=='mcp' and not get_settings().mcp_enabled:
        raise PlanError('MCP 已停用，请选择本地计算')
    with obs.stage('agent.plan'):
        steps = plan(text)
        for step in steps:
            if step['kind'] in DESCRIPTIONS:
                policy.check_tool(step['kind'])
            step['tool_mode']=tool_mode
    row = AgentRun(id=uuid4().hex, owner=owner, steps=steps,
                   session_id=session_id, state=state_for(steps))
    obs.correlate('agent.'+row.id)
    db.add(row)
    db.commit()
    return describe(row)


def describe(row):
    items = deepcopy(row.steps)
    for step in items:
        if step['state']=='pending' and any(items[j]['state']!='done' for j in step['deps']):
            step['state']='blocked'
    done = [s for s in items if s['state']=='done']
    return dict(id=row.id, revision=row.revision, state=row.state, steps=items,
                created_at=row.created_at, updated_at=row.updated_at,
                recoverable=row.state=='running' and time.time()-row.updated_at >= LEASE,
                max_attempts=MAX_ATTEMPTS, completed=len(done),
                elapsed_ms=sum(s['elapsed_ms'] for s in items),
                retries=sum(max(0,s['attempts']-1) for s in items))


def store(db, owner, run_id, rev, steps, state):
    result = db.execute(update(AgentRun).where(
        AgentRun.id==run_id, AgentRun.owner==owner, AgentRun.revision==rev
    ).values(state=state, steps=steps, revision=rev+1, updated_at=time.time())
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        db.rollback()
        raise Conflict
    db.commit()
    db.expire_all()


def execute(db, step, steps, scope):
    if step['kind']=='knowledge':
        history = []
        cursor = step
        while cursor['deps'] and len(history)<6:
            cursor = steps[cursor['deps'][0]]
            history.insert(0, cursor['text'])
        result = RAGService(db).answer(step['text'], session_id=scope, history=history)
        trace = result['retrieval']
        audit = trace.get('audit',{})
        if audit.get('status') not in ('matched','extract') or audit.get('uncovered'):
            return dict(state='clarify', answer=result['answer'], error='evidence',
                        retrieval=trace, sources=result['sources'])
        return dict(answer=result['answer'],retrieval=trace,sources=result['sources'])
    kind=step['kind']
    parents=[steps[i] for i in step['deps']]
    mode=step.get('tool_mode','local')
    routing=dict(transport='local')
    try:
        if mode in ('mcp','auto') and kind in DESCRIPTIONS:
            routing['transport']='mcp'
            try:
                if not get_settings().mcp_enabled:
                    raise mcp_client.Unavailable('disabled')
                payload=arguments(kind,step['text'],parents)
                return dict(**mcp_client.call(kind,payload), **routing)
            except mcp_client.Unavailable as exc:
                reason=str(exc)
                if mode=='mcp':
                    obs.failure('mcp_'+reason)
                    return dict(state='failed',error='mcp_'+reason,transport='mcp',
                                answer='MCP 调用未完成，检查服务后可重试此步骤。')
                obs.fallback('mcp.'+reason)
                routing.update(transport='local',fallback=reason)
        return dict(**calculation(kind,step['text'],parents),**routing)
    except (ValueError, OverflowError):
        return dict(state='clarify',answer=HINTS[kind],error='conditions',**routing)


def transition(db, row, revision, action, index=None, replacement=None):
    obs.correlate('agent.'+row.id)
    owner, run_id, scope = row.owner, row.id, row.session_id
    if revision!=row.revision or row.state not in ('ready','waiting','running'):
        raise Conflict
    steps = deepcopy(row.steps)
    if action=='cancel':
        for s in steps:
            if s['state'] in ('running','pending','failed','clarify'):
                s['state']='cancelled'
        state='cancelled'
    elif action=='recover':
        if not describe(row)['recoverable']:
            raise Conflict
        for s in steps:
            if s['state']=='running':
                s.update(state='failed', error='interrupted',answer='执行中断，请重试。')
        state=state_for(steps)
    elif action=='retry':
        if row.state=='running' or index is None or not 0<=index<len(steps):
            raise Conflict
        step=steps[index]
        if step['state'] not in ('failed','clarify') or step['attempts']>=MAX_ATTEMPTS:
            raise Conflict
        if replacement is not None:
            # Re-plan within the original slot. No changes to a completed dependency.
            text = safe_text(replacement).strip('。?! ')
            kind = route(text)
            if (BOUNDARY.search(text) or kind in ('clarify','unsupported')
                    or (kind!=step['kind'] and not (step['kind']=='clarify'
                                                    and kind not in ('budget','compare_orders')))):
                raise PlanError('请补全同一项任务，修改计划请新建任务')
            if kind in DESCRIPTIONS:
                policy.check_tool(kind)
            step.update(text=text,kind=kind)
        elif step['state']=='clarify':
            raise PlanError('请补全这一步的完整问题')
        for key in ('sources','retrieval','transport','fallback','total'):
            step.pop(key,None)
        step.update(state='pending',error=None,answer='')
        state=state_for(steps)
    elif action=='advance':
        i=next_step(steps)
        if row.state!='ready' or i is None:
            raise Conflict
        step=steps[i]
        policy.guard_agent(step['text'])
        if step['kind'] == 'knowledge':
            policy.scope_for(scope)
        else:
            policy.check_tool(step['kind'])
        step.update(state='running',attempts=step['attempts']+1)
        store(db,owner,run_id,revision,steps,'running')
        revision+=1
        start=time.perf_counter()
        try:
            with obs.stage('agent.step',tool=step['kind'],attempt=step['attempts']) as attrs:
                result=policy.review(execute(db,step,steps,scope))
                if result.get('fallback'):
                    policy.note('tool_fallback')
                if result.get('state') == 'failed':
                    policy.note('step_failed')
                attrs['result']=result.get('state','done')
                attrs['transport']=result.get('transport','rag')
        except Exception:
            obs.failure('agent_step_failed')
            result=dict(state='failed',error='service',answer='服务暂不可用，请稍后重试。')
        finally:
            # Release any read transaction before the compare-and-swap. Cancellation wins.
            db.rollback()
        step['elapsed_ms']+=round((time.perf_counter()-start)*1000)
        step.update(state='done')
        step.update(result)
        state=state_for(steps)
    else:
        raise Conflict
    store(db,owner,run_id,revision,steps,state)
    return describe(db.get(AgentRun,run_id))

def metrics(db, owner):
    """Operational rates only. A correct refusal is not a completed run."""
    rows = policy.visible(db.query(AgentRun.state, AgentRun.steps), AgentRun.session_id).filter_by(owner=owner).order_by(
        AgentRun.updated_at.desc()).limit(100)
    states = Counter()
    routes = {}
    times = []
    for state, steps in rows:
        states[state] += 1
        for step in steps:
            attempts = step['attempts']
            bucket = routes.setdefault(step['kind'],dict(planned=0,executed=0,done=0,retried=0,recovered=0))
            bucket['planned'] += 1
            if attempts and step['state'] not in ('running','pending','cancelled'):
                times.append(step['elapsed_ms'])
                bucket['executed'] += 1
                bucket['done'] += int(step['state']=='done')
                bucket['retried'] += int(attempts>1)
                bucket['recovered'] += int(attempts>1 and step['state']=='done')
    finished = sum(states[s] for s in ('completed','partial','stopped'))
    times.sort()
    return dict(total=sum(states.values()),states=dict(states),finished=finished,
                completed=states['completed'],routes=routes,
                p95_ms=times[ceil(len(times)*.95)-1] if times else None)
