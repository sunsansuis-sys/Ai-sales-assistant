"""Bounded local OCR / ASR subprocess, never fall back to a mock or to a network provider."""
from app.services import telemetry as obs
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

from app.config import get_settings

LIMIT = 12 * 1024 * 1024
WORKER = Path(__file__).resolve().parents[2] / 'scripts' / 'media_worker.py'
SLOT = threading.BoundedSemaphore(1)


class MediaError(ValueError):
    pass


def detect(data):
    if not 0 < len(data) <= LIMIT:
        raise MediaError('文件不能为空或超过 12 MB')
    for magic, kind, mime in (
        (b'\x89PNG\r\n\x1a\n','image','image/png'),(b'\xff\xd8\xff','image','image/jpeg'),
        (b'\x02#!SILK_V3','silk','audio/silk'),(b'#!SILK_V3','silk','audio/silk'),
        (b'OggS','ogg','audio/ogg'),(b'fLaC','flac','audio/flac'),(b'ID3','mp3','audio/mpeg')):
        if data.startswith(magic):
            return kind, mime
    if data[:4]==b'RIFF' and data[8:12]==b'WEBP':
        return 'image','image/webp'
    if data[:4]==b'RIFF' and data[8:12]==b'WAVE':
        return 'wav','audio/wav'
    if data[4:8]==b'ftyp':
        return 'mov','audio/mp4'
    if len(data)>2 and data[0]==255 and data[1]&224==224:
        return 'mp3','audio/mpeg'
    raise MediaError('不支持的格式，请提供已解密图片或 SILK、WAV、M4A、MP3、FLAC、OGG 音频')


def voice_file(ref):
    root = Path(get_settings().voice_file_path)
    if not root.is_absolute():
        root = WORKER.parents[1] / root
    name = (ref or '').replace('\\','/').split('/')[-1]
    if not name or ':' in name or name in ('.','..'):
        raise MediaError('缺少语音文件名')
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise MediaError('本地语音文件不存在，请检查 Voice 目录')
    if path.stat().st_size > LIMIT:
        raise MediaError('音频超过 12 MB')
    return path


def recognize(data):
    return run_worker(data, detect(data)[0])


@obs.observed('media.worker')
def run_worker(data, fmt):
    cfg = get_settings()
    python = Path(cfg.media_python or sys.executable)
    model = Path(cfg.whisper_model_dir)
    if not python.is_file():
        raise MediaError('请配置 MEDIA_PYTHON 本地识别环境')
    if fmt not in ('image','preview','clean_image') and not fmt.startswith('wav_') and not (model/'model.bin').is_file():
        raise MediaError('本地语音模型缺失，请检查 WHISPER_MODEL_DIR')
    if not SLOT.acquire(blocking=False):
        raise MediaError('本地识别正在运行，请稍后再试')
    try:
        env = dict(os.environ, HF_HUB_OFFLINE='1', PYTHONUTF8='1', OMP_NUM_THREADS='2')
        tmp = model.parent.parent/'tmp'
        if tmp.is_dir():
            env.update(TEMP=str(tmp),TMP=str(tmp),TMPDIR=str(tmp))
        result = subprocess.run([str(python),'-I','-B',str(WORKER),fmt,str(model)],input=data,
                                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=150,env=env)
        if fmt=='clean_image' and result.stdout.startswith(b'\x89PNG'):
            return result.stdout
        if (fmt=='preview' or fmt.startswith('wav_')) and result.stdout.startswith(b'RIFF'):
            return result.stdout
        output = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise MediaError('本地识别未完成，请检查依赖或缩短录音') from None
    finally:
        SLOT.release()
    if result.returncode:
        raise MediaError({'duration':'音频需在 180 秒以内','image_size':'仅支持 1200 万像素以内的单帧图片'}
                         .get(output.get('error'),'解码或识别失败，请核对本地依赖和文件格式'))
    if not output.get('segments'):
        raise MediaError('没有识别到有效文字或语音')
    return output
