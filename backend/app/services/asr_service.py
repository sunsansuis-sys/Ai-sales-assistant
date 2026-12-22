# -*- coding: utf-8 -*-
"""
ASR 语音转写服务（演示 / 本地 Whisper / 百炼 Paraformer）

engine 切换：.env 里 ASR_ENGINE=mock / whisper / dashscope
- mock     : 确定性伪转写，演示用（无需任何外部依赖）
- dashscope: 阿里云百炼 Paraformer 录音文件转写（paraformer-v2，复用 ARK_API_KEY 百炼 Key）
             链路：本地音频(FileStorage/Voice 挂载) → 上传 TOS 取预签名 URL → 异步任务 → 轮询取文本
- whisper  : 本地 faster-whisper，模型和运行环境与多模态库共享


"""
import hashlib
import os
import random
import time
import uuid
from datetime import datetime

from sqlalchemy.orm import Session as DBSession

from app.config import get_settings
from app.models.chat import KnowledgeArticle, RawChat
from app.models.ecommerce import EcAsrTranscript

settings = get_settings()

# 客户语音常见内容池（Mock 转写用，按消息ID哈希取，结果可复现）
VOICE_SAMPLES = [
    "你好，我想问下这个订单什么时候能发货呀，着急用。",
    "东西收到了，但是包装有点破损，商品倒是没事，你看怎么处理？",
    "这个价格能不能再优惠一点？我在别家看到比你们便宜五十。",
    "我家是北方的，零下十几度，这个电池续航会不会掉得很厉害？",
    "发票开好了吗？公司报销需要专票，税号我之前发你了。",
    "上次买的那个用着不错，想再回购两套送给爸妈，有老客优惠吗？",
    "跨境那个包裹清关要多久啊？海关会不会收税？",
    "尺寸有点小了，能换个大一码吗？运费谁出？",
]

# 老板口播素材池（讲话/管理理念 → 知识库）
BOSS_SPEECHES = [
    ("关于复购", "客户买完第一次不是结束，是刚刚开始。私域的复购率做到三成以上，我们才有资格谈规模。每个客服要把'售后回访'当成第二次销售的开场，别怕打扰，怕的是客户不把你当自己人。"),
    ("关于价格战", "总有兄弟问我，别家降价我们跟不跟。我的答案是：不跟价，跟价值。客户嫌贵，你把赠品、质保、服务清单摆出来，把账算给他看，让他明白省下的钱会在售后加倍还回去。"),
    ("关于跨境清关卡壳", "清关出问题，第一时间通知客户，比等包裹到了再说强十倍。信任就是这么攒的。所有清关异常，两小时之内必须有话术触达，这是红线。"),
    ("关于团队", "我不看谁加班时间长，我看谁的客户满意度高、复购高、退货处理得快。客服不是成本部门，是第二个销售部门，跟单表上见真章。"),
    ("关于好评", "好评不是求来的，是设计出来的。签收后二十四小时内回访，先解决问题再提请求，话术库里都有模板，别自己瞎编。"),
]


def _deterministic_text(key: str, pool: list) -> str:
    idx = int(hashlib.md5(str(key).encode()).hexdigest(), 16) % len(pool)
    return pool[idx]


DASHSCOPE_API_BASE = "https://dashscope.aliyuncs.com/api/v1"
PARAFORMER_MODEL = os.getenv("ASR_PARAFORMER_MODEL", "paraformer-v2")
DASHSCOPE_TIMEOUT_SEC = int(os.getenv("ASR_DASHSCOPE_TIMEOUT", "300"))


def _resolve_local_audio(audio_ref: str) -> str:
    """把 audio_ref 解析为 Voice 挂载目录下的真实文件路径（只取 basename，防路径穿越）"""
    name = (audio_ref or "").replace("\\", "/").split("/")[-1]
    if not name:
        raise FileNotFoundError("音频引用为空")
    base = settings.voice_file_path or "../FileStorage/Voice"
    cand = os.path.join(base, name)
    if os.path.isfile(cand):
        return cand
    raise FileNotFoundError(f"找不到音频文件: {name}（请放入 FileStorage/Voice 目录，容器内路径 {base}）")


def _dashscope_file_transcribe(local_path: str) -> tuple[str, float]:
    """百炼 Paraformer 录音文件转写：TOS 上传 → 预签名 GET URL → 异步任务 → 轮询 → 拉取文本"""
    import requests
    from app.services.model_network import model_request

    from app.services import tos_service

    api_key = settings.ark_api_key  # 百炼(DashScope) Key，与 LLM/Embedding 共用
    if not api_key:
        raise RuntimeError("未配置百炼 Key（ARK_API_KEY），无法使用 dashscope ASR 引擎")

    # 1) 上传音频到 TOS，生成公网可达的预签名下载 URL（阿里云侧联网抓取）
    ext = os.path.splitext(local_path)[1].lstrip(".").lower() or "m4a"
    object_key = f"asr/{datetime.now():%Y%m%d}/{uuid.uuid4().hex}.{ext}"
    with open(local_path, "rb") as f:
        tos_service.upload_object(object_key, f.read(), content_type=f"audio/{ext}")
    file_url = tos_service.generate_presigned_download_url(object_key, expires=3600)

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        # 2) 提交异步转写任务（file_urls 单次仅支持 1 个 URL）
        resp = model_request('post',
            f"{DASHSCOPE_API_BASE}/services/audio/asr/transcription",
            headers={**headers, "X-DashScope-Async": "enable"},
            json={
                "model": PARAFORMER_MODEL,
                "input": {"file_urls": [file_url]},
                "parameters": {"language_hints": ["zh"]},
            },
            timeout=30,
        )
        data = resp.json()
        task_id = (data.get("output") or {}).get("task_id")
        if not task_id:
            raise RuntimeError(f"Paraformer 任务提交失败: {data.get('code')} {data.get('message')}")

        # 3) 轮询任务状态
        deadline = time.time() + DASHSCOPE_TIMEOUT_SEC
        output = {}
        while time.time() < deadline:
            st = model_request('get', f"{DASHSCOPE_API_BASE}/tasks/{task_id}", headers=headers, timeout=30).json()
            output = st.get("output") or {}
            status = output.get("task_status")
            if status == "SUCCEEDED":
                break
            if status in ("FAILED", "CANCELED", "UNKNOWN"):
                raise RuntimeError(f"Paraformer 任务失败: {output}")
            time.sleep(2)
        else:
            raise RuntimeError(f"Paraformer 转写超时（{DASHSCOPE_TIMEOUT_SEC}s）")

        # 4) 拉取转写结果 JSON（transcription_url 有效期 24h，立即下载）
        results = output.get("results") or []
        first = results[0] if results else {}
        if first.get("code") and first["code"] != "SUCCESS":
            raise RuntimeError(f"Paraformer 文件转写失败: {first}")
        turl = first.get("transcription_url")
        if not turl:
            raise RuntimeError(f"Paraformer 未返回 transcription_url: {results}")
        payload = model_request('get', turl, timeout=30).json()

        texts, last_end = [], 0
        for tr in payload.get("transcripts") or []:
            if tr.get("text"):
                texts.append(tr["text"])
            for s in tr.get("sentences") or []:
                last_end = max(last_end, int(s.get("end_time") or 0))
        duration = round(last_end / 1000.0, 1) if last_end else round(os.path.getsize(local_path) / 16000.0, 1)
        text = "\n".join(texts).strip()
        if not text:
            raise RuntimeError("Paraformer 返回空转写结果")
        return text, duration
    finally:
        # 转写完成后清理 TOS 临时对象（失败也不留垃圾）
        try:
            tos_service.delete_object(object_key)
        except Exception:
            pass


def _engine_transcribe(audio_ref: str, hint: str = "") -> tuple[str, float]:
    """引擎出口。Mock：从样本池取确定性文本；dashscope：百炼 Paraformer 真实转写。"""
    engine = (settings.asr_engine or "mock").lower()
    if engine == "mock":
        text = _deterministic_text(audio_ref + hint, VOICE_SAMPLES)
        dur = round(4 + (len(text) % 20) * 0.45, 1)
        return text, dur
    if engine == "dashscope":
        return _dashscope_file_transcribe(_resolve_local_audio(audio_ref))
    if engine == 'whisper':
        from app.services.media_recognition import recognize, voice_file, MediaError, detect
        data=voice_file(audio_ref).read_bytes()
        if detect(data)[0]=='image':
            raise MediaError('请选择音频文件')
        output=recognize(data)
        return '\n'.join(s['text'] for s in output['segments']),output['duration']
    raise NotImplementedError('可用 ASR 引擎为 mock、whisper、dashscope')


def transcribe_voice_message(db: DBSession, msg: RawChat, speaker: str = "") -> EcAsrTranscript:
    """转写一条微信语音消息（msg_type=34）"""
    ref = msg.voice_path or f"Voice/{msg.msg_server_id or msg.id}.mp3"
    text, dur = _engine_transcribe(ref, hint=msg.session_id)
    t = EcAsrTranscript(
        source_type="wechat_voice", raw_chat_id=msg.id, audio_ref=ref,
        speaker=speaker or msg.sender_name or msg.session_id,
        text=text, duration_sec=dur, language="zh",
        engine=f"{settings.asr_engine}-v1", created_at=datetime.now(),
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def transcribe_local_file(db: DBSession, name: str) -> EcAsrTranscript:
    """转写 Voice 目录下已放置的真实音频文件（如 test.m4a），结果写入转写记录表"""
    if settings.asr_engine.lower()=='whisper':
        from app.services.media_recognition import voice_file
        local = voice_file(name)
    else:
        local = _resolve_local_audio(name)
    text, dur = _engine_transcribe(os.path.basename(local))
    t = EcAsrTranscript(
        source_type="upload", raw_chat_id=None,
        audio_ref=os.path.basename(local),
        speaker=os.path.basename(local),
        text=text, duration_sec=dur, language="zh",
        engine=f"{settings.asr_engine}-v1", created_at=datetime.now(),
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def import_boss_recording(db: DBSession, title: str = "", text: str = "") -> EcAsrTranscript:
    """老板口播/讲话录音入库。Mock：留空则从素材池自动生成转写文本。"""
    engine = "manual" if text.strip() else "mock-v1"
    if not text.strip():
        auto_title, auto_text = BOSS_SPEECHES[int(datetime.now().timestamp()) % len(BOSS_SPEECHES)]
        title = title or f"老板晨会讲话：{auto_title}"
        text = auto_text
    t = EcAsrTranscript(
        source_type="boss_recording",
        audio_ref=f"Recordings/boss_{datetime.now():%Y%m%d%H%M%S}.mp3",
        speaker="老板", text=text, duration_sec=round(len(text) / 4.5, 1),
        language="zh", engine=engine,
    )
    if title:
        t.speaker = f"老板（{title}）"
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


def push_to_knowledge(db: DBSession, t: EcAsrTranscript) -> KnowledgeArticle:
    """转写文本 → 知识提炼库（knowledge_articles，仅新增数据行，不改表结构）"""
    from app.services.embedding import get_embedding_service

    title_part = ""
    if "（" in (t.speaker or "") and t.speaker.startswith("老板（"):
        title_part = t.speaker[t.speaker.index("（") + 1:t.speaker.index("）")]
    scene = title_part or f"{t.source_type} 语音知识"
    article = KnowledgeArticle(
        scene=f"【ASR】{scene}",
        scene_category="knowledge",
        customer_says=t.audio_ref,
        recommended_response=t.text,
        key_points=[s for s in _split_sentences(t.text)[:3]],
        source_type="asr",
        confidence=0.75,
        is_verified=False,
    )
    try:
        emb = get_embedding_service().embed_texts([f"{scene}\n{t.text[:500]}"])[0]
        article.embedding = emb
    except Exception:
        article.embedding = None  # embedding 服务不可用时仍可入库，只是暂不参与语义检索
    db.add(article)
    db.commit()
    db.refresh(article)
    t.pushed_to_kb = True
    t.kb_article_id = article.id
    db.commit()
    return article


def _split_sentences(text: str) -> list:
    out, cur = [], ""
    for ch in text:
        cur += ch
        if ch in "。！？；":
            if len(cur.strip()) >= 6:
                out.append(cur.strip())
            cur = ""
    if cur.strip() and len(cur.strip()) >= 6:
        out.append(cur.strip())
    return out
