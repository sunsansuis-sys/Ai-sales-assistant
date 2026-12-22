"""Agent bridge to a fixed, read-only local MCP process. No caller-supplied command or URL."""
import asyncio
import contextvars
from app.services.capacity import count
from contextlib import asynccontextmanager
import os
from pathlib import Path
import sys

from app.config import get_settings
from app.services import telemetry as obs, governance
from app.services.mcp_contract import NAME, DESCRIPTIONS, EXAMPLES, input_type, output_type

ENTRY = Path(__file__).resolve().parents[1]/'mcp_server.py'


class Unavailable(Exception):
    pass


class Rejected(ValueError):
    pass


@asynccontextmanager
async def connect(names=None):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    # Use the backend interpreter. Only forward explicitly configured Python import paths.
    env={'PYTHONUTF8':'1','PYTHONDONTWRITEBYTECODE':'1'}
    env['AIWXCHAT_MCP_TOOLS'] = ','.join(names if names is not None else (k for k in DESCRIPTIONS if governance.allowed(k)))
    if os.environ.get('PYTHONPATH'):
        env['PYTHONPATH']=os.environ['PYTHONPATH']
    params=StdioServerParameters(command=sys.executable,args=['-B',str(ENTRY)],env=env)
    with open(os.devnull,'w') as errors:
        async with stdio_client(params,errlog=errors) as streams:
            async with ClientSession(*streams) as session:
                yield session


def compatible(tool):
    return (tool.name in DESCRIPTIONS and tool.annotations is not None
            and tool.annotations.readOnlyHint is True and tool.annotations.destructiveHint is False
            and tool.inputSchema==input_type(tool.name).model_json_schema()
            and tool.outputSchema==output_type(tool.name).model_json_schema())


async def exchange(session, name=None, args=None):
    cached = getattr(session, '_sales_catalog', None)
    if cached is None:
        with obs.stage('mcp.initialize'):
            info=await session.initialize()
        if info.serverInfo.name!=NAME or info.capabilities.tools is None:
            return 'contract',None
        with obs.stage('mcp.tools.list'):
            page=await session.list_tools()
        catalog={t.name:t for t in page.tools if compatible(t)}
        if page.nextCursor or len(page.tools)!=len(catalog) or catalog.keys()!={k for k in DESCRIPTIONS if governance.allowed(k)}:
            return 'contract',None
        session._sales_catalog = info,catalog
    else:
        info,catalog = cached
        if catalog.keys() != {k for k in DESCRIPTIONS if governance.allowed(k)}:
            return 'contract',None
    if name is None:
        tools=[dict(name=k,description=DESCRIPTIONS[k],example=EXAMPLES[k],
                    inputSchema=t.inputSchema,outputSchema=t.outputSchema) for k,t in catalog.items()]
        return 'ok',dict(server=NAME,version=info.serverInfo.version,protocol=info.protocolVersion,
                         transport='stdio',tools=tools)
    if name not in catalog:
        return 'rejected',None
    with obs.stage('mcp.tools.call',tool=name) as span:
        result=await session.call_tool(name,arguments=args)
        if result.isError:
            if (result.meta or {}).get('aiwxchat/error')=='unavailable':
                span['error.type']='server'
                return 'server',None
            span['result']='rejected'
            return 'rejected',None
        try:
            value=output_type(name).model_validate(result.structuredContent)
        except ValueError:
            span['error.type']='contract'
            return 'contract',None
        span['result']='verified'
        return 'ok',value.model_dump()


class Channel:
    """Enter and exit the SDK cancel scope in the same task, outside request contexts."""
    def __init__(self, names):
        self.ready = asyncio.get_running_loop().create_future()
        self.stop = asyncio.Event()
        self.owner = asyncio.create_task(self.serve(names),context=contextvars.Context())

    async def serve(self,names):
        try:
            async with connect(names) as session:
                count('mcp_started')
                self.ready.set_result(session)
                await self.stop.wait()
        except BaseException:
            if not self.ready.done():
                self.ready.set_exception(Unavailable('transport'))

    async def close(self):
        self.stop.set()
        if not self.ready.done() or self.ready.cancelled():
            self.owner.cancel()
        await asyncio.gather(self.owner,return_exceptions=True)


class Pool:
    def __init__(self,size):
        self.loop=asyncio.get_running_loop()
        self.size=size
        self.groups={}

    async def run(self,name,args):
        names=tuple(sorted(k for k in DESCRIPTIONS if governance.allowed(k)))
        if names not in self.groups:
            self.groups[names]=(asyncio.Semaphore(self.size),[])
        sem,idle=self.groups[names]
        async with sem:
            channel=idle.pop() if idle else Channel(names)
            reuse=False
            try:
                session=await channel.ready
                if hasattr(session,'_sales_catalog'):
                    count('mcp_reused')
                result=await exchange(session,name,args)
                reuse=result[0] in ('ok','rejected')
                return result
            finally:
                if reuse and not channel.owner.done():
                    idle.append(channel)
                else:
                    await channel.close()

    async def close(self):
        await asyncio.gather(*(c.close() for _,idle in self.groups.values() for c in idle))
        self.groups.clear()


pool=None


async def request(name=None,args=None):
    if name is not None and not governance.allowed(name):
        raise Rejected
    with obs.stage('mcp.stdio'):
        try:
            async with asyncio.timeout(get_settings().mcp_timeout_seconds):
                if pool is None:
                    async with connect() as session:
                        status,result=await exchange(session,name,args)
                elif asyncio.get_running_loop() is pool.loop:
                    status,result=await pool.run(name,args)
                else:
                    task=asyncio.run_coroutine_threadsafe(pool.run(name,args),pool.loop)
                    status,result=await asyncio.wrap_future(task)
        except TimeoutError:
            raise Unavailable('timeout') from None
        except Exception:
            raise Unavailable('transport') from None
        if status=='rejected':
            raise Rejected
        if status!='ok':
            raise Unavailable(status)
        return result


def call(name,args):
    if name not in DESCRIPTIONS:
        raise Rejected
    return asyncio.run(request(name,input_type(name).model_validate(args).model_dump()))
