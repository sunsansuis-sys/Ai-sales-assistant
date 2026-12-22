"""Authenticated, isolated workflow controls. All steps are constructed server-side."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.services import governance as policy
from app.deps import get_current_user
from app.models.agent import AgentRun
from app.models.database import get_db
from app.services import agent, mcp_client
from app.config import get_settings
from app.services.agent_plan import PlanError

router = APIRouter(prefix='/api/agent', tags=['Sales Agent'])


class NewRun(BaseModel):
    model_config = ConfigDict(extra='forbid')
    tool_mode: Literal['local','mcp','auto'] = 'local'
    question: str = Field(min_length=1, max_length=1600)
    session_id: str | None = Field(default=None,min_length=1,max_length=100)


class Command(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=1)
    action: Literal['advance','cancel','retry','recover']
    index: int | None = Field(default=None,ge=0,lt=8)
    replacement: str | None = Field(default=None,min_length=1,max_length=1600)


def owned(run_id: str, db: Session = Depends(get_db), user=Depends(get_current_user)):
    row=policy.visible(db.query(AgentRun), AgentRun.session_id).filter_by(id=run_id,owner=user.id).one_or_none()
    if not row:
        raise HTTPException(404,'任务不存在')
    return row


@router.get('/mcp/tools')
async def discover(user=Depends(get_current_user)):
    if not get_settings().mcp_enabled:
        raise HTTPException(503,'本机 MCP 工具已停用')
    try:
        catalog = await mcp_client.request()
        catalog['tools'] = [dict(t, risk=policy.RISK[t['name']]) for t in catalog['tools']
                            if policy.allowed(t['name'])]
        return catalog
    except mcp_client.Unavailable as exc:
        raise HTTPException(503,'无法验证 MCP 工具目录，请检查后端依赖和服务配置') from exc


@router.post('/runs',status_code=201)
def start(request: NewRun, db: Session = Depends(get_db), user=Depends(get_current_user)):
    try:
        policy.guard_agent(request.question)
        return policy.review(agent.create(db,user.id,request.question,policy.scope_for(request.session_id),request.tool_mode))
    except PlanError as exc:
        raise HTTPException(422,str(exc)) from exc


@router.get('/runs')
def history(db: Session = Depends(get_db), user=Depends(get_current_user)):
    rows=policy.visible(db.query(AgentRun), AgentRun.session_id).filter_by(owner=user.id).order_by(AgentRun.updated_at.desc()).limit(30)
    return [dict(id=r.id, title=policy.review(r.steps[0]['text'][:42]), state=r.state, updated_at=r.updated_at) for r in rows]


@router.get('/metrics')
def metrics(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return agent.metrics(db,user.id)


@router.get('/runs/{run_id}')
def detail(row=Depends(owned)):
    return policy.review(agent.describe(row))


@router.post('/runs/{run_id}')
def control(cmd: Command, row=Depends(owned), db: Session = Depends(get_db)):
    try:
        policy.guard_agent(cmd.replacement)
        return policy.review(agent.transition(db,row,**cmd.model_dump()))
    except PlanError as exc:
        raise HTTPException(422,str(exc)) from exc
    except agent.Conflict:
        raise HTTPException(409,'任务状态发生变化，请刷新后继续') from None
