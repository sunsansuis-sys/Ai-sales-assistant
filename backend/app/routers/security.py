"""Administrative changes and read-only audit queries."""
from typing import Literal, Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.deps import get_current_user
from app.models.user import User
from app.models.database import get_db
from app.models.chat import KnowledgeChunk, KnowledgeArticle, Session as Chat
from app.services.governance import Audit, Grant, PERMISSIONS, RISK, state, note, deny

router = APIRouter(prefix='/api/security', tags=['Security'])


@router.get('/me')
def me(user=Depends(get_current_user)):
    return dict(role=user.role, permissions=sorted(PERMISSIONS[user.role]), sessions=state.get()['grants'])


def scopes(db):
    return db.query(Chat.session_id).union(db.query(KnowledgeChunk.session_id),
                                           db.query(KnowledgeArticle.source_session_id))


@router.get('/users')
def users(db: Session = Depends(get_db)):
    grants = {}
    for g in db.query(Grant).order_by(Grant.session_id):
        grants.setdefault(g.user_id, []).append(g.session_id)
    return dict(roles={k:sorted(v) for k,v in PERMISSIONS.items()}, risk=RISK,
                sessions=sorted(s for s, in scopes(db) if s),
                users=[dict(id=u.id, username=u.username, role=u.role, active=u.is_active,
                            sessions=grants.get(u.id, [])) for u in db.query(User).order_by(User.id)])


class Policy(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    role: Literal['admin','sales','user','auditor']
    active: bool
    sessions: list[Annotated[str, Field(min_length=1,max_length=100)]] = Field(max_length=500)


@router.put('/users/{uid}')
def change(uid: int, data: Policy, db: Session = Depends(get_db), actor=Depends(get_current_user)):
    ctx = state.get()
    ctx['target'] = uid
    if uid == actor.id:
        deny('self_change_denied', '禁止修改自己的权限')
    # Serialize administrator changes before rechecking the acting account.
    admins = db.query(User).filter_by(role='admin', is_active=True).order_by(User.id).with_for_update().all()
    if actor.id not in {u.id for u in admins}:
        deny('role_denied','权限已变更')
    user = db.get(User, uid)
    if not user:
        raise HTTPException(404,'账号不存在')
    new = set(data.sessions)
    if (new and data.role not in ('sales','user')) or new - {s for s, in scopes(db)}:
        raise HTTPException(422,'请确认角色和会话范围')
    old = {s for s, in db.query(Grant.session_id).filter_by(user_id=uid)}
    event = f'policy_changed,{user.role}->{data.role},active={int(data.active)},added={len(new-old)},removed={len(old-new)}'
    user.role, user.is_active = data.role, data.active
    db.query(Grant).filter_by(user_id=uid).delete()
    db.add_all(Grant(user_id=uid, session_id=s) for s in new)
    # Permission changes must commit together with their audit record.
    db.add(Audit(actor=actor.id, role='admin', target=uid, operation='policy.update',
                 trace=ctx['trace'], events=event, status=200))
    db.commit()
    note('policy_saved')
    return {'ok':True}


@router.get('/events')
def events(actor: int | None = None, trace: str | None = None, incidents: bool = False,
           before: int | None = None, limit: int = Query(50,ge=1,le=200), db: Session = Depends(get_db)):
    query = db.query(Audit)
    if actor is not None:
        query = query.filter_by(actor=actor)
    if trace:
        query = query.filter_by(trace=trace)
    if incidents:
        query = query.filter(Audit.events != '')
    if before:
        query = query.filter(Audit.id < before)
    return query.order_by(Audit.id.desc()).limit(limit).all()
