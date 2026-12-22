"""Stored offline runs. The admin API accepts no command, paths or model credentials."""
import json
from pathlib import Path
import subprocess
import sys
from threading import Lock
from uuid import uuid4

from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[2]
REPORTS = ROOT / '.cache' / 'media-baselines'
SLOT = Lock()


def _load(path):
    if path.is_symlink() or not path.is_file():
        raise HTTPException(404,'未找到该报告')
    try:
        return json.loads(path.read_text(encoding='utf8'))
    except (OSError,ValueError):
        raise HTTPException(500,'评测报告不可读') from None


def detail(key):
    from uuid import UUID
    try:
        name=UUID(key).hex
    except ValueError:
        raise HTTPException(404,'未找到该报告') from None
    return dict(id=name, **_load(REPORTS/(name+'.json')))


def history():
    return [dict(id=p.stem, **_load(p)) for p in
            sorted(REPORTS.glob('*.meta'),key=lambda p:p.stat().st_mtime,reverse=True)[:20]
            if not p.is_symlink() and p.with_suffix('.json').is_file()]


def run():
    if not SLOT.acquire(blocking=False):
        raise HTTPException(409,'本进程已有离线评测正在运行')
    try:
        result=subprocess.run([sys.executable,'-B',str(ROOT/'scripts'/'media_baseline.py')],
                              capture_output=True,timeout=360,check=True)
        report=json.loads(result.stdout)
        key=uuid4().hex
        REPORTS.mkdir(parents=True,exist_ok=True)
        meta={k:report[k] for k in ('created','fingerprint','version')}
        for suffix,content in [('json',report),('meta',meta)]:
            temp=REPORTS/(key+'.tmp')
            temp.write_text(json.dumps(content,ensure_ascii=False,allow_nan=False),encoding='utf8')
            temp.replace(REPORTS/(key+'.'+suffix))
        return dict(id=key,**report)
    except subprocess.TimeoutExpired:
        raise HTTPException(504,'评测超时，请检查本地识别环境') from None
    except (OSError,subprocess.CalledProcessError,ValueError):
        raise HTTPException(500,'离线评测失败，请检查依赖、评测文件和缓存目录权限') from None
    finally:
        SLOT.release()
