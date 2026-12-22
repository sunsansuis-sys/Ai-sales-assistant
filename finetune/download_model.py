"""Download only safetensors and tokenizer metadata. Verify HF blob identities before use."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1, sha256
import json
from pathlib import Path
import time

import requests

MODEL = 'Qwen/Qwen2.5-3B-Instruct'
REV = 'aa8e72537993ba99e69dfaafa59ed015b17504d1'
ROOT = Path('D:/AI_Models')
BASE = ROOT / 'models' / MODEL.split('/')[1]
FILES = ('model-00001-of-00002.safetensors', 'model-00002-of-00002.safetensors',
         'config.json', 'generation_config.json', 'tokenizer_config.json', 'tokenizer.json',
         'merges.txt', 'vocab.json', 'model.safetensors.index.json', 'LICENSE', 'README.md')


def check(path, meta):
    if not path.is_file() or path.stat().st_size != meta['size']:
        return False
    if 'lfs' in meta:
        digest = sha256()
        expected = meta['lfs']['sha256']
    else:
        digest = sha1(f"blob {meta['size']}\0".encode())
        expected = meta['blobId']
    with path.open('rb') as f:
        for block in iter(lambda: f.read(4 << 20), b''):
            digest.update(block)
    return digest.hexdigest() == expected


def fetch(meta):
    name = meta['rfilename']
    path = BASE / name
    if check(path, meta):
        print('verified', name, flush=True)
        return
    if path.exists():
        raise ValueError('Existing file has a different hash: ' + name)
    part = BASE / (name + '.partial')
    if meta['size'] > 100_000_000:
        from transfer import download_parts
        download_parts([f'https://huggingface.co/{MODEL}/resolve/{REV}/{name}',
                        f'https://www.modelscope.cn/models/{MODEL}/resolve/master/{name}'],
                       meta['size'], part)
    for attempt in range(6):
        if check(part, meta):
            break
        start = part.stat().st_size if part.exists() else 0
        if start >= meta['size']:
            raise ValueError('Check partial file: ' + name)
        url = f'https://huggingface.co/{MODEL}/resolve/{REV}/{name}'
        if attempt % 2:
            url = f'https://www.modelscope.cn/models/{MODEL}/resolve/master/{name}'
        try:
            headers = {'Range': f'bytes={start}-'} if start else {}
            with requests.get(url, stream=True, timeout=(20, 90), headers=headers) as r:
                if r.status_code not in (200, 206):
                    print(name, r.status_code, flush=True)
                    continue
                if r.status_code == 206 and not r.headers.get('Content-Range', '').startswith(f'bytes {start}-'):
                    continue
                with part.open('ab' if r.status_code == 206 else 'wb') as f:
                    for data in r.iter_content(2 << 20):
                        f.write(data)
                        if f.tell() > meta['size']:
                            raise ValueError('Unexpected file size: ' + name)
        except requests.RequestException as error:
            print(name, type(error).__name__, flush=True)
            time.sleep(attempt + 1)
    if not check(part, meta):
        raise ValueError('Incomplete file: ' + name)
    part.rename(path)
    print('verified', name, meta['size'], flush=True)


if __name__ == '__main__':
    BASE.mkdir(parents=True, exist_ok=True)
    response = requests.get(f'https://huggingface.co/api/models/{MODEL}/revision/{REV}?blobs=true', timeout=30)
    response.raise_for_status()
    data = response.json()
    if data['sha'] != REV:
        raise ValueError('Unexpected model revision')
    files = {x['rfilename']: x for x in data['siblings']}
    selected = [files[name] for name in FILES]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(fetch, selected))
    (BASE / 'verified.json').write_text(json.dumps(dict(revision=REV, files=selected), indent=2), encoding='utf-8')
