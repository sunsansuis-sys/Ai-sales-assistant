"""Process-local back pressure, provider isolation and bounded diagnostics."""
from collections import Counter, OrderedDict
from contextlib import contextmanager
from threading import BoundedSemaphore, Lock
from time import monotonic

from app.config import get_settings

stats = Counter()
lock = Lock()


def count(key):
    with lock:
        stats[key] += 1


class Busy(RuntimeError):
    pass


class Limits:
    def __init__(self, cfg, clock=monotonic):
        self.cfg = cfg
        self.clock = clock
        self.slots = BoundedSemaphore(cfg.model_concurrency)
        self.mutex = Lock()
        self.tokens = OrderedDict()
        self.circuits = {}

    def consume(self, key, rate, burst):
        with self.mutex:
            now = self.clock()
            last, credit = self.tokens.pop(key, (now, burst))
            credit = min(burst, credit + (now-last)*rate)
            self.tokens[key] = now, credit-1 if credit >= 1 else credit
            if len(self.tokens)>8192:
                self.tokens.popitem(last=False)
            return credit>=1

    @contextmanager
    def model(self, name):
        cfg = self.cfg
        if not self.slots.acquire(timeout=cfg.model_wait_seconds):
            count('model_busy')
            raise Busy('model_busy')
        try:
            with self.mutex:
                state = self.circuits.setdefault(name, dict(errors=0,until=0,probe=False))
                if state['probe'] or state['until'] > self.clock():
                    count('circuit_rejected')
                    raise Busy('circuit_open')
                probe = bool(state['until'])
                state['probe'] = probe
            started = success = False
            try:
                if not self.consume(('provider',name),cfg.model_qps,cfg.model_burst):
                    count('model_throttled')
                    raise Busy('model_rate')
                started = True
                yield
                success = True
            finally:
                with self.mutex:
                    if started and not success:
                        state['errors'] += 1
                        if probe or state['errors'] >= cfg.model_failures:
                            state['until'] = self.clock()+cfg.model_cooldown
                            count('circuit_opened')
                    elif success and (probe or not state['until']):
                        state.update(errors=0,until=0)
                    if probe:
                        state['probe'] = False
        finally:
            self.slots.release()


limits = Limits(get_settings())


async def offload(fn, kwargs):
    # Blocking SQLAlchemy and synchronous provider SDKs stay off the ASGI loop.
    import asyncio
    import anyio
    from functools import partial
    loop=asyncio.get_running_loop()
    if not hasattr(loop,'_rag_slots'):
        loop._rag_slots=asyncio.Semaphore(get_settings().rag_parallelism)
    slots=loop._rag_slots
    try:
        await asyncio.wait_for(slots.acquire(),timeout=get_settings().db_pool_wait)
    except TimeoutError:
        count('rag_saturated')
        raise Busy('rag_busy') from None
    try:
        return await anyio.to_thread.run_sync(partial(fn,**kwargs))
    finally:
        slots.release()


async def stream(events):
    try:
        while True:
            chunk=await offload(lambda:next(events,None),{})
            if chunk is None:
                return
            yield chunk
    except Busy:
        yield 'data: {"type":"error","content":"服务繁忙，请稍后重试"}\n\ndata: [DONE]\n\n'
    finally:
        events.close()
