"""Bounded and resumable HTTP range transfers. Callers verify full SHA256 before installation."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import time

import requests


def download_parts(urls, size, partial: Path, workers=10, step=8 << 20):
    # Requests can finish in any order. Persist offsets only after flushing bytes.
    journal = partial.with_suffix('.ranges')
    if journal.exists():
        state = json.loads(journal.read_text(encoding='ascii'))
        if not partial.exists() or state['size'] != size:
            raise ValueError('Range journal does not match partial download')
        step = state['step']
    else:
        partial.touch(exist_ok=True)
        state = dict(first=partial.stat().st_size, done=[], size=size, step=step)
    completed = set(state['done'])

    def checkpoint():
        file.flush()
        temp = journal.with_suffix('.ranges.tmp')
        temp.write_text(json.dumps(state), encoding='ascii')
        temp.replace(journal)

    def segment(start):
        end = min(start + step, size) - 1
        for i in range(8):
            url = urls[(i + start // step) % len(urls)]
            try:
                with requests.get(url, headers={'Range': f'bytes={start}-{end}'},
                                  stream=True, timeout=(20, 90)) as response:
                    if (response.status_code == 206 and
                            response.headers.get('Content-Range') == f'bytes {start}-{end}/{size}'):
                        data = response.content
                        if len(data) == end - start + 1:
                            with lock:
                                file.seek(start)
                                file.write(data)
                                state['done'].append(start)
                                checkpoint()
                            return
            except requests.RequestException:
                pass
            time.sleep(min(5, i + 1))
        raise RuntimeError(f'Cannot download range {start}-{end}')

    from threading import Lock
    lock = Lock()
    with partial.open('r+b') as file, ThreadPoolExecutor(workers) as pool:
        checkpoint()
        tasks = [pool.submit(segment, offset) for offset in range(state['first'], size, step)
                 if offset not in completed]
        for task in as_completed(tasks):
            task.result()
