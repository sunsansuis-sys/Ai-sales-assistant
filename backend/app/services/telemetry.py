"""Privacy-bounded OTEL tracing. Never capture exception text, raw URLs, headers or prompts."""
import asyncio
from weakref import WeakKeyDictionary
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
import logging
import math
import re
from threading import Lock
import time

from sqlalchemy import delete, event
from sqlalchemy.engine import Engine
from app.config import get_settings
from app.models.database import get_engine
from app.models.telemetry import Operation

log = logging.getLogger(__name__)
_active = ContextVar('ai_operation',default=None)
_lock = Lock()
_sdk = None
lost = 0
MAX_SPANS = 192


@event.listens_for(Engine,'before_cursor_execute')
def _database_start(conn,cursor,statement,parameters,context,many):
    if _active.get() is not None:
        context._ai_start=time.perf_counter()


def _database_end(context,failed=False):
    op=_active.get()
    start=getattr(context,'_ai_start',None)
    if op is None or start is None:
        return
    elapsed=_elapsed(start)
    info=op['summary']
    info['db_queries']+=1
    info['db_ms']=round(info['db_ms']+elapsed,3)
    if failed:
        info['db_errors']+=1
    if failed or elapsed>=100:
        op['root'].add_event('db.query',{'db.duration_ms':elapsed,'db.failed':failed})


@event.listens_for(Engine,'after_cursor_execute')
def _database_done(conn,cursor,statement,parameters,context,many):
    _database_end(context)


@event.listens_for(Engine,'handle_error')
def _database_error(error):
    _database_end(error.execution_context,True)


class SDK:
    def __init__(self, settings):
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.sampling import ALWAYS_ON
        from opentelemetry.sdk.metrics import MeterProvider
        resource = Resource({'service.name':settings.otel_service_name})
        self.provider = TracerProvider(resource=resource,sampler=ALWAYS_ON)
        endpoint = settings.otel_exporter_otlp_endpoint.rstrip('/')
        readers = []
        if endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
            exporter = OTLPSpanExporter(endpoint=endpoint+'/v1/traces',timeout=4)
            self.provider.add_span_processor(BatchSpanProcessor(exporter))
            readers.append(PeriodicExportingMetricReader(
                OTLPMetricExporter(endpoint=endpoint+'/v1/metrics',timeout=4),export_interval_millis=30000))
        self.meters = MeterProvider(resource=resource,metric_readers=readers)
        self.tracer = self.provider.get_tracer('aiwxchat')
        meter = self.meters.get_meter('aiwxchat')
        self.latency = meter.create_histogram('ai.operation.duration',unit='s')
        self.tokens = meter.create_counter('gen_ai.client.token.usage',unit='{token}')
        self.cost = meter.create_counter('ai.cost.estimated',unit='CNY')
        self.fallbacks = meter.create_counter('ai.fallbacks')
        self.calls = meter.create_counter('ai.model.calls')


def sdk():
    global _sdk
    with _lock:
        if _sdk is None:
            _sdk = SDK(get_settings())
        return _sdk


def available():
    if not get_settings().observability_enabled:
        return False
    try:
        sdk()
        return True
    except Exception:
        return False


def shutdown():
    global _sdk
    with _lock:
        old, _sdk = _sdk, None
    if old:
        old.provider.shutdown()
        old.meters.shutdown()


def traceparent():
    op = _active.get()
    if op:
        return f"00-{op['trace']}-{op['summary']['root']}-01"


def correlate(group):
    op = _active.get()
    if op and re.fullmatch(r'(agent\.[a-f0-9]{32}|job\.\d+)',group):
        op['group_id'] = group
        op['root'].set_attribute('ai.workflow.id',group)


def failure(reason):
    op = _active.get()
    if op:
        op['summary']['failure'] = reason


def fallback(reason):
    op = _active.get()
    if not op:
        return
    reasons = op['summary']['fallbacks']
    reasons[reason] = reasons.get(reason,0)+1
    op['root'].add_event('ai.fallback',{'ai.reason':reason})
    sdk().fallbacks.add(1,{'ai.reason':reason})


def _elapsed(start):
    return round((time.perf_counter()-start)*1000,3)


@contextmanager
def stage(name, **attributes):
    op = _active.get()
    if not op:
        yield {}
        return
    from opentelemetry import trace
    parent = trace.get_current_span().get_span_context()
    start = time.perf_counter()
    with sdk().tracer.start_as_current_span(name,record_exception=False,set_status_on_exception=False) as span:
        entry = dict(name=name,id=f'{span.get_span_context().span_id:016x}',parent=f'{parent.span_id:016x}',
                     offset=_elapsed(op['start']),attrs=attributes)
        if len(op['spans']) < MAX_SPANS:
            op['spans'].append(entry)
        else:
            op['summary']['omitted'] += 1
        try:
            yield attributes
        except BaseException as exc:
            attributes['error.type'] = type(exc).__name__
            raise
        finally:
            entry['ms'] = _elapsed(start)
            if attributes.get('error.type'):
                span.set_status(trace.StatusCode.ERROR)
            span.set_attributes({k:v for k,v in attributes.items() if type(v) in (str,bool,int,float)})


def observed(name):
    def decorate(fn):
        @wraps(fn)
        def timed(*args,**kwargs):
            with stage(name):
                return fn(*args,**kwargs)
        return timed
    return decorate


def _read(obj,key):
    return obj.get(key) if isinstance(obj,dict) else getattr(obj,key,None)


def usage(attrs, model, data=None, *, nano=None, outcome='ok', rates=None, audio_ms=None):
    op = _active.get()
    if not op:
        return
    model = str(model)
    if not re.fullmatch(r'[\w./:-]{1,96}',model,re.ASCII) or model.startswith('sk-'):
        model = 'unknown'
    counts=[]
    for key in ('prompt_tokens','completion_tokens'):
        n = _read(data,key)
        counts.append(n if type(n) is int and 0<=n<10**9 else None)
    if rates is None or (rates and None in rates):
        rates = get_settings().observability_rates.get(model)
    if nano is None and rates and len(rates)==2 and None not in counts and all(
            type(x) in (float,int) and math.isfinite(x) and 0<=x<1e9 for x in rates):
        nano = round(sum(n*r for n,r in zip(counts,rates))*1000)
    attrs.update({'gen_ai.request.model':model,'ai.outcome':outcome})
    if outcome!='ok':
        attrs['error.type']=outcome
    if audio_ms is not None:
        attrs['ai.audio_ms']=audio_ms
    meters = sdk()
    labels = {'gen_ai.request.model':model}
    meters.calls.add(1,dict(labels,outcome=outcome))
    models = op['summary']['models']
    totals = models.setdefault(model,dict(calls=0,errors=0,inputs=0,outputs=0,unknown_usage=0,unknown_cost=0,nano=0))
    totals['calls']+=1
    totals['errors']+=int(outcome!='ok')
    totals['unknown_usage']+=int(None in counts)
    for key,n in zip(('input','output'),counts):
        if n is not None:
            totals[key+'s']+=n
            attrs['gen_ai.usage.'+key+'_tokens']=n
            meters.tokens.add(n,dict(labels,direction=key))
    if nano is not None:
        totals['nano']+=nano
        attrs['ai.cost.nano_cny']=nano
        meters.cost.add(nano/1e9,labels)
    else:
        totals['unknown_cost']+=1


@contextmanager
def model_call(name, model, rates=None):
    from app.services.capacity import limits
    with stage(name) as attrs, limits.model(model):
        capture = {}
        try:
            yield capture
        except BaseException as exc:
            capture['outcome']=type(exc).__name__
            raise
        finally:
            usage(attrs,model,capture.get('usage'),rates=rates,outcome=capture.get('outcome','ok'))
            if 'first_ms' in capture:
                attrs['ai.first_token_ms']=capture['first_ms']


def stream_chat(client, **kwargs):
    with model_call('gen_ai.stream',kwargs.get('model')) as capture:
        start=time.perf_counter()
        for chunk in client.chat.completions.create(**kwargs):
            if getattr(chunk,'usage',None) is not None:
                capture['usage']=chunk.usage
            if 'first_ms' not in capture and chunk.choices and chunk.choices[0].delta.content:
                capture['first_ms']=_elapsed(start)
            yield chunk


def complete(client, *, telemetry_rates=None, **kwargs):
    with model_call('gen_ai.chat',kwargs.get('model'),telemetry_rates) as capture:
        result = client.chat.completions.create(**kwargs)
        capture['usage'] = getattr(result,'usage',None)
        return result


@contextmanager
def operation(name, parent=None, worker=False):
    from opentelemetry import trace
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
    instance = sdk()
    ctx = TraceContextTextMapPropagator().extract({'traceparent':parent} if parent else {})
    kind = trace.SpanKind.CONSUMER if worker else trace.SpanKind.SERVER
    with instance.tracer.start_as_current_span(name,context=ctx,kind=kind,record_exception=False,
                                               set_status_on_exception=False) as root:
        sc = root.get_span_context()
        op = dict(root=root,start=time.perf_counter(),started=int(time.time()*1000),
                  trace=f'{sc.trace_id:032x}',route=name,code=None,spans=[],
                  summary=dict(root=f'{sc.span_id:016x}',models={},fallbacks={},omitted=0,
                               db_queries=0,db_ms=0,db_errors=0))
        from app.releases import manifest
        release = manifest(get_settings())
        op['summary']['release'] = release['fingerprint']
        root.set_attribute('deployment.fingerprint',release['fingerprint'])
        token = _active.set(op)
        try:
            yield op
        except BaseException as exc:
            failure(type(exc).__name__)
            raise
        finally:
            _active.reset(token)
            op['duration']=_elapsed(op.pop('start'))
            op.pop('root')
            info=op['summary']
            code=op['code']
            failed=info.get('failure') or (code and code>=500)
            op['status']=('error' if failed else 'rejected' if code and code>=400 else
                          'degraded' if info['fallbacks'] else 'ok')
            root.update_name(op['route'])
            root.set_attributes({'db.queries':info['db_queries'],'db.duration_ms':info['db_ms'],
                                 'db.errors':info['db_errors']})
            root.set_attribute('ai.status',op['status'])
            if code:
                root.set_attribute('http.response.status_code',code)
            if failed:
                root.set_status(trace.StatusCode.ERROR)
                root.set_attribute('error.type',info.get('failure','http_5xx'))
            instance.latency.record(op['duration']/1000,{'ai.route':op['route'],'ai.status':op['status']})


@contextmanager
def batch(snapshot, engine):
    parent=(snapshot.options or {}).get('_traceparent')
    if not parent or not get_settings().observability_enabled:
        yield
        return
    try:
        sdk()
    except Exception:
        yield
        return
    op=None
    try:
        with operation('worker.batch',parent,worker=True) as op:
            correlate('job.'+str(snapshot.id))
            with stage('pipeline.batch',kind=snapshot.kind,attempt=snapshot.retries+1):
                yield
    finally:
        if op and 'duration' in op:
            save(op,engine)


def current_trace():
    return (_active.get() or {}).get('trace')


_sweeps = WeakKeyDictionary()


def sweep_due(conn, table):
    # Write every record, but avoid table-wide expiry work per HTTP request.
    with _lock:
        clocks = _sweeps.setdefault(conn.engine,{})
        now = time.monotonic()
        if now < clocks.get(table,0):
            return False
        clocks[table] = now+60
        return True


def save(op,engine=None):
    global lost
    try:
        with (engine or get_engine()).begin() as conn:
            conn.execute(Operation.__table__.insert().values(**op))
            cutoff=int(time.time()*1000)-get_settings().observability_retention_days*86400000
            if sweep_due(conn,'operations') or op['started'] < cutoff:
                conn.execute(delete(Operation).where(Operation.started<cutoff))
    except Exception as exc:
        lost+=1
        if lost==1 or lost%100==0:
            log.warning('Telemetry persistence unavailable (%s)',type(exc).__name__)


class TraceMiddleware:
    def __init__(self,app):
        self.app=app

    async def __call__(self,scope,receive,send):
        path=scope.get('path','')
        if (scope['type']!='http' or not path.startswith('/api/') or
                path.startswith('/api/admin/observability') or scope['method']=='OPTIONS'
                or not get_settings().observability_enabled):
            return await self.app(scope,receive,send)
        if not available():
            log.warning('OpenTelemetry unavailable, serving request without trace')
            return await self.app(scope,receive,send)
        parent=dict(scope['headers']).get(b'traceparent',b'').decode('ascii','ignore')
        async def traced_send(message):
            if message['type']=='http.response.start':
                op['code']=message['status']
                message.setdefault('headers',[]).append((b'x-trace-id',op['trace'].encode()))
            await send(message)
        op=None
        try:
            with operation('http.request',parent) as op:
                try:
                    await self.app(scope,receive,traced_send)
                finally:
                    template=getattr(scope.get('route'),'path','unmatched')
                    op['route']=scope['method']+' '+template
                    op['root'].set_attribute('http.route',template)
                    if not op['code']:
                        op['code']=500
        finally:
            if op and 'duration' in op:
                await asyncio.to_thread(save,op)
