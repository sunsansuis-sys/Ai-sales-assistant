"""Review local recognition before projecting approved text into the shared retrieval index."""
from app.services import telemetry as obs
from hashlib import sha256
import json
import math
import re
from uuid import uuid4

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.models.chat import KnowledgeChunk as Chunk, RawChat, uses_pgvector
from app.models.media import MediaAsset
from app.services.embedding import get_embedding_service
from app.services.filter import get_data_filter
from app.services.grounding import UNSAFE
from app.services.media_recognition import detect, recognize, MediaError, voice_file
from app.services.query_context import topics
from app.services.voice_alignment import align, return_reason


def fields(text):
    def unique(values):
        return list(dict.fromkeys(values))[:20]
    result = dict(
        models=unique(re.findall(r'(?<![A-Za-z0-9])[a-zA-Z]{1,10}[-_]?\d{1,8}[a-zA-Z0-9-]*(?![A-Za-z0-9])',text)),
        amounts=unique(re.findall(r'(?:[¥￥]\s*\d+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?\s*元)',text)),
        periods=unique(re.findall(r'[一二三四五六七八九十半两\d]+(?:个)?(?:小时|工作日|天|月|年)',text)),
        topics=topics(text))
    reason=return_reason(text)
    if reason:
        result['return_reason']=[reason]
    return result


def clean_lines(lines):
    mask = get_data_filter().desensitize
    if not 1 <= len(lines) <= 120 or sum(map(len,lines)) > 12000:
        raise MediaError('请拆分资料，每份最多 120 段、12000 字')
    cleaned = [mask(line).strip() for line in lines]
    if any(len(line)>1000 or UNSAFE.search(line) for line in cleaned):
        raise MediaError('文本过长或含控制指令，请核实资料')
    if not any(re.search(r'[\u4e00-\u9fffA-Za-z0-9]',re.sub(r'\[\w+\]','',line)) for line in cleaned):
        raise MediaError('脱敏后没有有效内容')
    return cleaned


@obs.observed('media.ingest')
def ingest(db, data=None, raw_id=None, route='local', consent=False, trace=None):
    from app.services import media_gateway
    if route not in ('local','auto','vision') or (route!='local' and not consent):
        raise MediaError('请明确授权此次原件外发，或选择仅本地识别')
    if trace is None:
        trace = {}
    msg = db.get(RawChat,raw_id) if raw_id is not None else None
    if raw_id is not None and (not msg or msg.msg_type not in (3,34)):
        raise MediaError('请指定微信图片或语音消息')
    if data is None:
        if not msg or msg.msg_type!=34:
            raise MediaError('请上传图片或录音，或指定本地微信语音消息')
        ref = msg.voice_path or (f'{msg.msg_server_id}.mp3' if msg.msg_server_id else '')
        data = voice_file(ref).read_bytes()
    fmt, mime = detect(data)
    modality = 'image' if fmt=='image' else 'voice'
    if msg and (msg.msg_type==3) != (modality=='image'):
        raise MediaError('文件类型与微信消息不一致')
    if route=='vision' and fmt!='image':
        raise MediaError('商品外观分析只适用于图片')
    prefix = b'vision:' if route=='vision' else b''
    fingerprint=sha256(prefix+str(raw_id).encode()+b':'+data).hexdigest()
    old=db.query(MediaAsset).filter_by(fingerprint=fingerprint).first()
    if old:
        trace.update(reused=True)
        return old
    session_id = msg.session_id if msg else None
    db.rollback()
    result=None
    if route!='local':
        try:
            result=media_gateway.perceive(db,data,visual=route=='vision')
        except (media_gateway.Unavailable, MediaError) as exc:
            trace['fallback']=str(exc) if isinstance(exc,media_gateway.Unavailable) else 'preparation'
            if route=='vision':
                raise MediaError('视觉分析不可用，无法使用文字识别代替外观判断') from None
    if result is None:
        if trace.get('fallback'):
            obs.fallback('media.'+trace['fallback'])
        result=recognize(data)
    segments=result['segments']
    if modality=='voice':
        segments=align(segments)
    lines=clean_lines([s['text'] for s in segments])
    for line, segment in zip(lines,segments):
        segment['text']=line
    item=MediaAsset(id=uuid4().hex, fingerprint=fingerprint, original=data, mime=mime,
                    raw_id=raw_id, session_id=session_id, modality=modality, engine=result['engine'],
                    segments=segments, fields=fields('\n'.join(lines)))
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        old=db.query(MediaAsset).filter_by(fingerprint=fingerprint).first()
        if not old:
            raise
        return old
    return item


def embed_texts(db, texts, embedder):
    if not embedder.configured:
        raise MediaError('请先配置统一向量服务，或选择仅关键词发布')
    try:
        rows=embedder.embed_texts(texts)
        if len(rows)!=len(texts):
            raise ValueError
        vectors=[[float(v) for v in row] for row in rows]
        if (not vectors or len({len(v) for v in vectors})!=1 or
                any(not any(v) or not all(map(math.isfinite,v)) for v in vectors)):
            raise ValueError
        if uses_pgvector(db) and len(vectors[0])!=1024:
            raise ValueError
        return vectors
    except Exception:
        raise MediaError('向量化失败或维度不匹配，原发布状态未改变') from None


class Stale(Exception):
    pass


@obs.observed('media.review')
def change(db, item, revision, action, reviewer, lines=None, vector=False):
    if revision!=item.revision:
        raise Stale
    key, kind, source_id, session = item.id, item.modality, item.raw_id, item.session_id
    segments = [dict(s) for s in item.segments]
    values = dict(revision=revision+1, indexed=0, state='draft', reviewer=reviewer)
    chunks = []
    if action=='publish':
        if lines is None or len(lines)!=len(segments):
            raise MediaError('请逐段确认识别文字，段数必须一致')
        lines=clean_lines(lines)
        for segment,line in zip(segments,lines):
            segment['text']=line
        info=fields('\n'.join(lines))
        values.update(segments=segments,fields=info,state='published')
        for i,segment in enumerate(segments,1):
            if not segment['text']:
                continue
            # Keep a shared SKU only for cards that identify a single model.
            model = info['models'][0] if len(info['models'])==1 else ''
            title = (model+' '+('图片文字' if kind=='image' else '语音转写')).strip()
            location={k:segment[k] for k in ('box','start','end','whole') if k in segment}
            meta=dict(asset_id=key, modality=kind, segment=i, revision=revision+1, **location)
            chunks.append(Chunk(topic_summary=title, content_block=segment['text'],
                                chunk_type='media_'+kind, source_ids=[source_id] if source_id else [],
                                session_id=session,entities=meta))
        if vector:
            db.rollback()
            texts=[c.topic_summary+'\n'+c.content_block for c in chunks]
            vecs=embed_texts(db,texts,get_embedding_service())
            for c,v in zip(chunks,vecs):
                c.embedding=v if uses_pgvector(db) else json.dumps(v)
            values['indexed']=len(chunks)
    elif action not in ('withdraw','delete'):
        raise MediaError('操作无效')
    try:
        result=db.execute(update(MediaAsset).where(MediaAsset.id==key,MediaAsset.revision==revision)
                          .values(**values).execution_options(synchronize_session=False))
        if result.rowcount!=1:
            raise Stale
        db.query(Chunk).filter(Chunk.chunk_type=='media_'+kind,
                               Chunk.entities['asset_id'].as_string()==key).delete(synchronize_session=False)
        if action=='delete':
            db.query(MediaAsset).filter_by(id=key).delete(synchronize_session=False)
        else:
            db.add_all(chunks)
        db.commit()
        db.expire_all()
    except Exception:
        db.rollback()
        raise
    return db.get(MediaAsset,key) if action!='delete' else None
