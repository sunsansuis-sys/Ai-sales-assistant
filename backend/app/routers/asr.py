# -*- coding: utf-8 -*-
"""
ASR 语音转写 API：微信语音转写 / 老板口播入库 / 一键进知识提炼
引擎由 ASR_ENGINE 配置切换（当前 mock），真实引擎入口在 services/asr_service.py。
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc, func
from sqlalchemy.orm import Session as DBSession

from app.config import get_settings
from app.deps import require_admin
from app.models.chat import RawChat
from app.models.database import get_db
from app.models.ecommerce import EcAsrTranscript
from app.services import asr_service
from app.services.media_recognition import MediaError

router = APIRouter(prefix="/api/asr", tags=["asr"], dependencies=[Depends(require_admin)])


class BossRecordingRequest(BaseModel):
    title: Optional[str] = ""
    text: Optional[str] = ""


class TranscribeVoiceRequest(BaseModel):
    raw_chat_id: int


class TranscribeFileRequest(BaseModel):
    name: str  # FileStorage/Voice（容器内 /data/voice）目录下的音频文件名，如 test.m4a


def _t_dict(t: EcAsrTranscript) -> dict:
    return {
        "id": t.id, "source_type": t.source_type, "raw_chat_id": t.raw_chat_id,
        "audio_ref": t.audio_ref, "speaker": t.speaker, "text": t.text,
        "duration_sec": t.duration_sec, "language": t.language, "engine": t.engine,
        "pushed_to_kb": t.pushed_to_kb, "kb_article_id": t.kb_article_id,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }


def _completed_voices(db):
    done_ids = db.query(EcAsrTranscript.raw_chat_id).filter(
        EcAsrTranscript.source_type == "wechat_voice",
        EcAsrTranscript.raw_chat_id != None)  # noqa: E711
    if get_settings().asr_engine.lower() == "whisper":
        done_ids = done_ids.filter(EcAsrTranscript.engine.like("whisper%"))
    return done_ids


@router.get("/stats")
def stats(db: DBSession = Depends(get_db)):
    s = get_settings()
    pending = db.query(func.count(RawChat.id)).filter(RawChat.msg_type == 34).scalar()
    done_ids = _completed_voices(db)
    pending_untranscribed = db.query(func.count(RawChat.id)).filter(
        RawChat.msg_type == 34, ~RawChat.id.in_(done_ids)).scalar()
    return {
        "engine": s.asr_engine,
        "voice_messages_total": pending,
        "voice_messages_pending": pending_untranscribed,
        "transcripts": db.query(func.count(EcAsrTranscript.id)).scalar(),
        "boss_recordings": db.query(func.count(EcAsrTranscript.id)).filter(
            EcAsrTranscript.source_type == "boss_recording").scalar(),
        "pushed_to_kb": db.query(func.count(EcAsrTranscript.id)).filter(
            EcAsrTranscript.pushed_to_kb == True).scalar(),  # noqa: E712
    }


@router.get("/pending-voices")
def pending_voices(limit: int = Query(50, ge=1, le=200), db: DBSession = Depends(get_db)):
    """待转写的微信语音消息（msg_type=34 且尚无转写记录）"""
    done_ids = _completed_voices(db)
    rows = db.query(RawChat).filter(
        RawChat.msg_type == 34,
        ~RawChat.id.in_(done_ids)
    ).order_by(desc(RawChat.timestamp)).limit(limit).all()
    return {"items": [{
        "raw_chat_id": r.id, "session_id": r.session_id,
        "sender_name": r.sender_name, "voice_path": r.voice_path,
        "msg_server_id": r.msg_server_id,
        "timestamp": r.timestamp,
        "has_audio_file": bool(r.voice_path),
    } for r in rows], "total": len(rows)}


@router.post("/transcribe-voice")
def transcribe_voice(body: TranscribeVoiceRequest, db: DBSession = Depends(get_db)):
    msg = db.query(RawChat).get(body.raw_chat_id)
    if not msg:
        raise HTTPException(404, "消息不存在")
    if msg.msg_type != 34:
        raise HTTPException(400, f"消息类型 {msg.msg_type} 不是语音(34)")
    exist = db.query(EcAsrTranscript).filter(
        EcAsrTranscript.source_type == "wechat_voice",
        EcAsrTranscript.raw_chat_id == msg.id).order_by(EcAsrTranscript.id.desc()).first()
    if exist and not (get_settings().asr_engine.lower() == "whisper" and not (exist.engine or "").startswith("whisper")):
        return {"existed": True, **_t_dict(exist)}
    try:
        t = asr_service.transcribe_voice_message(db, msg, speaker=msg.sender_name or msg.session_id)
    except MediaError as e:
        raise HTTPException(422, str(e)) from e
    except NotImplementedError as e:
        raise HTTPException(501, str(e))
    return {"existed": False, **_t_dict(t)}


@router.post("/transcribe-file", status_code=201)
def transcribe_file(body: TranscribeFileRequest, db: DBSession = Depends(get_db)):
    """转写一个已放入 FileStorage/Voice 目录的真实音频文件（m4a/mp3/wav 等，经百炼 Paraformer）"""
    import os
    name = os.path.basename(body.name.replace("\\", "/"))
    if not name:
        raise HTTPException(400, "文件名不能为空")
    try:
        t = asr_service.transcribe_local_file(db, name)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except MediaError as e:
        raise HTTPException(422, str(e)) from e
    except NotImplementedError as e:
        raise HTTPException(501, str(e))
    except Exception as e:
        raise HTTPException(502, f"转写失败: {e}")
    return _t_dict(t)


@router.post("/boss-recording", status_code=201)
def boss_recording(body: BossRecordingRequest, db: DBSession = Depends(get_db)):
    """老板讲话/口播入库。不传 text 则 Mock 自动生成一段口播内容。"""
    try:
        t = asr_service.import_boss_recording(db, title=body.title or "", text=body.text or "")
    except MediaError as e:
        raise HTTPException(422, str(e)) from e
    except NotImplementedError as e:
        raise HTTPException(501, str(e))
    return _t_dict(t)


@router.get("/transcripts")
def list_transcripts(
    source_type: Optional[str] = None, search: Optional[str] = None,
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
    db: DBSession = Depends(get_db),
):
    q = db.query(EcAsrTranscript)
    if source_type:
        q = q.filter(EcAsrTranscript.source_type == source_type)
    if search:
        q = q.filter(EcAsrTranscript.text.like(f"%{search}%"))
    total = q.count()
    rows = q.order_by(desc(EcAsrTranscript.id)).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [_t_dict(t) for t in rows], "total": total,
            "page": page, "page_size": page_size}


@router.post("/transcripts/{tid}/to-knowledge")
def to_knowledge(tid: int, db: DBSession = Depends(get_db)):
    t = db.query(EcAsrTranscript).get(tid)
    if not t:
        raise HTTPException(404, "转写记录不存在")
    if t.pushed_to_kb:
        raise HTTPException(400, f"已入过知识库（文章 id={t.kb_article_id}）")
    if (t.engine or "").startswith("mock"):
        raise HTTPException(422, "模拟转写不可发布，请重新识别或录入人工文本")
    if (t.engine or "").startswith("whisper"):
        raise HTTPException(422, "请在后台多模态知识库导入原件并校对后发布，以便保留来源定位")
    article = asr_service.push_to_knowledge(db, t)
    return {"ok": True, "article_id": article.id,
            "scene": article.scene,
            "note": "已写入知识提炼库（knowledge_articles 新数据行）"}


@router.delete("/transcripts/{tid}")
def delete_transcript(tid: int, db: DBSession = Depends(get_db)):
    t = db.query(EcAsrTranscript).get(tid)
    if not t:
        raise HTTPException(404, "转写记录不存在")
    db.delete(t); db.commit()
    return {"ok": True}
