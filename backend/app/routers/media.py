"""Administrative ingestion, correction and original media access."""
from typing import Literal
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.deps import require_admin
from app.models.database import get_db
from app.models.media import MediaAsset
from app.models.chat import RawChat
from app.services import media, media_baseline
from app.services.media_recognition import MediaError, LIMIT, run_worker

router=APIRouter(prefix='/api/admin/media',tags=['Multimodal'],dependencies=[Depends(require_admin)])


class Action(BaseModel):
    action: Literal['publish','withdraw','delete']
    revision: int = Field(ge=1)
    lines: list[str] | None = Field(default=None,max_length=120)
    vector: bool = False


def describe(row, detail=False):
    result=dict(id=row.id,modality=row.modality,raw_id=row.raw_id,engine=row.engine,
                state=row.state,indexed=row.indexed,revision=row.revision,created_at=row.created_at,
                fields=row.fields,mime=row.mime,count=len(row.segments))
    if detail:
        result['segments']=row.segments
    return result


def get_asset(asset_id:str,db:Session=Depends(get_db)):
    item=db.get(MediaAsset,asset_id)
    if not item:
        raise HTTPException(404,'资料不存在')
    return item


@router.get('')
def listing(page:int=Query(1,ge=1),db:Session=Depends(get_db)):
    q=db.query(MediaAsset)
    return dict(total=q.count(),items=[describe(r) for r in q.order_by(
        MediaAsset.created_at.desc(),MediaAsset.id).offset((page-1)*10).limit(10)])


@router.get('/voices')
def voices(db:Session=Depends(get_db)):
    rows=db.query(RawChat.id,RawChat.timestamp).filter(
        RawChat.msg_type==34, RawChat.voice_path.isnot(None), RawChat.voice_path!=''
    ).order_by(RawChat.timestamp.desc()).limit(100)
    return [dict(id=r.id,timestamp=r.timestamp) for r in rows]


@router.post('')
def recognize(file:UploadFile|None=File(None),raw_id:int|None=Form(None,ge=1),
              route:Literal['local','auto','vision']=Form('local'), consent:bool=Form(False),
              db:Session=Depends(get_db)):
    try:
        data=file.file.read(LIMIT+1) if file else None
        trace={}
        return dict(describe(media.ingest(db,data,raw_id,route,consent,trace),True), routing=trace)
    except MediaError as exc:
        raise HTTPException(422,str(exc)) from exc


@router.get('/usage')
def usage(db:Session=Depends(get_db)):
    from app.services.media_gateway import usage_report
    return usage_report(db)


@router.get('/baselines')
def baselines():
    return media_baseline.history()


@router.post('/baselines')
def run_baseline():
    return media_baseline.run()


@router.get('/baselines/{key}')
def baseline(key: str):
    return media_baseline.detail(key)


@router.get('/{asset_id}')
def detail(item=Depends(get_asset)):
    return describe(item,True)


@router.get('/{asset_id}/original')
def original(play:bool=False,item=Depends(get_asset)):
    data,mime=item.original,item.mime
    if play and mime=='audio/silk':
        try:
            data,mime=run_worker(data,'preview'),'audio/wav'
        except MediaError as exc:
            raise HTTPException(422,str(exc)) from exc
    return Response(data,media_type=mime,headers={
        'X-Content-Type-Options':'nosniff','Cache-Control':'private, no-store',
        'Content-Disposition':'attachment; filename="media"'})


@router.post('/{asset_id}')
def review(cmd:Action,item=Depends(get_asset),db:Session=Depends(get_db),admin=Depends(require_admin)):
    try:
        row=media.change(db,item,reviewer=admin.id,**cmd.model_dump())
        return describe(row,True) if row else dict(deleted=True)
    except MediaError as exc:
        raise HTTPException(422,str(exc)) from exc
    except media.Stale:
        raise HTTPException(409,'资料已更新，请重新选择后复核') from None
