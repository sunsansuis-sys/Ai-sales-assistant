import { useEffect, useState } from 'react'
import { Activity, ChevronDown, RefreshCw, X } from 'lucide-react'
import api from '../api'

type Counts = Record<string, number>
type Capacity = { counters: Counts; workers:number; pool:string; mcp_pools:number }
type Usage = {
  calls:number; errors:number; inputs:number; outputs:number; unknown_usage:number; unknown_cost:number; nano:number
}
type Operation = {
  id:number; started:number; duration:number; trace:string; status:string; code:number|null; route:string; group_id?:string
  summary:{ release?:string; db_queries?:number; db_ms?:number; db_errors?:number; root:string; omitted:number; models:Record<string,Usage>; fallbacks:Counts; failure?:string }
}
type Detail = Operation & { spans: {
  id:string; parent:string; name:string; offset:number; ms:number; attrs:Record<string, string|number|boolean>
}[] }
type Dashboard = {
  enabled:boolean; available:boolean; otlp:boolean; lost:number; limited:boolean; start:number; end:number
  count:number; errors:number; rejected:number; slow:number; degraded:number; slow_ms:number
  p50:number|null; p95:number|null; p99:number|null; fallbacks:Counts; failures:Counts; models:Record<string,Usage>
  trend:{start:number;count:number;errors:number;degraded:number;p95:number|null}[]
  routes:{name:string;count:number;p95:number}[]; records:Operation[]
}
const endpoint='/admin/observability'
const field='rounded-lg bg-dark-800 border border-dark-500 px-2 py-1.5 text-gray-200 min-w-0'
const statusNames:Record<string,string>={all:'全部状态',ok:'成功',error:'异常',degraded:'已降级',rejected:'请求被拒',slow:'慢请求'}
const reasons:Record<string,string>={
  'mcp.server':'MCP 工具服务异常','mcp.transport':'MCP 连接失败','mcp.timeout':'MCP 超时','mcp.contract':'工具协议不匹配','mcp.disabled':'MCP 已停用',
  embedding_unavailable:'嵌入服务不可用',invalid_vectors:'无效向量',reranker_unavailable:'精排回退本地',
  tool_unavailable:'工具不可用',batch_retry:'批次重试',stream_failed:'流式响应中断',
  agent_step_failed:'智能体步骤失败',chunk_vector_unavailable:'对话向量异常',article_vector_unavailable:'知识向量异常',
}
const ms=(n:number|null)=>n===null?'—':n.toLocaleString(undefined,{maximumFractionDigits:2})+' ms'
const cny=(n:number)=>'¥'+(n/1e9).toFixed(6)
const clock=(n:number)=>new Date(n).toLocaleTimeString('zh-CN',{hour12:false})
const rate=(n:number,total:number)=>total? (100*n/total).toFixed(1)+'%':'—'

function Reasons({title,counts}:{title:string;counts:Counts}) {
  const entries=Object.entries(counts).sort((a,b)=>b[1]-a[1])
  return <div className="flex-1 rounded-lg bg-dark-800 p-3">
    <h4 className="mb-2 font-medium text-gray-200">{title}</h4>
    {!entries.length && <span className="text-gray-500">暂无记录</span>}
    {entries.map(([name,n])=><div key={name} className="flex items-center gap-2 my-1">
      <span className="w-40 truncate" title={name}>{reasons[name] || name}</span>
      <div className="flex-1 rounded-full bg-dark-600 h-1.5"><div className="bg-amber-400 rounded-full h-full" style={{width:rate(n,entries[0][1])}}/></div>
      <span className="tabular-nums">{n}</span>
    </div>)}
  </div>
}

function Timeline({op}:{op:Detail}) {
  const depth=new Map<string,number>([[op.summary.root,-1]])
  const width=Math.max(op.duration,.001)
  return <div className="rounded-lg bg-dark-800 p-3 space-y-2">
    <p className="break-all text-gray-300">{op.route} · {clock(op.started)} · {ms(op.duration)} · {statusNames[op.status]}</p>
    <code className="block break-all text-sky-300">{op.trace}</code>
    {op.summary.release && <p className="break-all">部署指纹 · {op.summary.release}</p>}
    <p>数据库执行 {op.summary.db_queries ?? 0} 次 · 累计 {ms(op.summary.db_ms ?? 0)} · 错误 {op.summary.db_errors ?? 0} 次</p>
    {op.summary.failure && <p className="text-red-300">{op.summary.failure}</p>}
    {Object.keys(op.summary.fallbacks).map(k=><p key={k} className="text-amber-300">降级 · {reasons[k] || k} · {k}</p>)}
    {!op.spans.length && <p>此请求只有入口记录</p>}
    <div className="overflow-x-auto"><div className="min-w-[520px]">
      {op.spans.map(s=>{
        const level=(depth.get(s.parent) ?? -1)+1
        depth.set(s.id,level)
        const attrs=Object.entries(s.attrs)
        return <div key={s.id} className="grid grid-cols-[210px_1fr_88px] items-center gap-2 py-1 border-b border-dark-600">
          <span className="truncate" title={s.name} style={{paddingLeft:level*10}}>{s.name}</span>
          <div className="relative h-2 bg-dark-600 rounded overflow-hidden">
            <div className={'absolute h-full rounded '+(s.attrs['error.type']?'bg-red-400':'bg-sky-400')}
              style={{left:rate(s.offset,width),width:rate(s.ms,width),minWidth:2}}/>
          </div>
          <span className="text-right tabular-nums">{ms(s.ms)}</span>
          {!!attrs.length && <div className="col-span-3 flex gap-2 flex-wrap text-gray-400">
            {attrs.map(([k,v])=><span key={k} className="break-all">{k} · {String(v)}</span>)}
          </div>}
        </div>
      })}
    </div></div>
    {!!op.summary.omitted && <p>另有 {op.summary.omitted} 个阶段未展示，用量仍计入汇总</p>}
  </div>
}

export default function ObservabilityPanel() {
  const [open,setOpen]=useState(false)
  const [auto,setAuto]=useState(false)
  const [minutes,setMinutes]=useState(60)
  const [status,setStatus]=useState('all')
  const [route,setRoute]=useState('')
  const [input,setInput]=useState('')
  const [trace,setTrace]=useState('')
  const [group,setGroup]=useState('')
  const [data,setData]=useState<Dashboard>()
  const [capacity,setCapacity]=useState<Capacity>()
  const [selected,select]=useState<number>()
  const [detail,setDetail]=useState<Detail>()
  const [refresh,reload]=useState(0)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [detailError,setDetailError]=useState(false)
  useEffect(()=>{
    if(!auto || !open) return
    const timer=setInterval(()=>{if(!document.hidden) reload(x=>x+1)},15000)
    return ()=>clearInterval(timer)
  },[open,auto])
  useEffect(()=>{
    if(!open) return
    const controller=new AbortController()
    const {signal}=controller
    setBusy(true)
    api.get<Capacity>('/admin/performance',{signal})
      .then(r=>{if(!signal.aborted) setCapacity(r.data)})
      .catch(()=>{if(!signal.aborted) setCapacity(undefined)})
    api.get<Dashboard>(endpoint,{params:{minutes,status,trace,group,route},signal})
      .then(r=>{if(!signal.aborted){setData(r.data);setError('')}})
      .catch(()=>{if(!signal.aborted) setError('监控数据加载失败，请检查管理员权限和后端服务。')})
      .finally(()=>{if(!signal.aborted) setBusy(false)})
    return ()=>controller.abort()
  },[open,refresh,minutes,status,trace,group,route])
  useEffect(()=>{
    setDetail(undefined)
    setDetailError(false)
    if(!selected || !open) return
    const controller=new AbortController()
    api.get<Detail>(endpoint+'/'+selected,{signal:controller.signal})
      .then(r=>{if(!controller.signal.aborted) setDetail(r.data)})
      .catch(()=>{if(!controller.signal.aborted) setDetailError(true)})
    return ()=>controller.abort()
  },[selected,open])
  function reset(){
    setRoute('');setStatus('all');setGroup('');setTrace('');setInput('');select(undefined)
  }
  const models=Object.entries(data?.models || {})
  const sum=(key:keyof Usage)=>models.reduce((n,[,v])=>n+v[key],0)
  const max=Math.max(1,...(data?.trend.map(b=>b.count)||[]))
  return <section className="mb-5 rounded-xl border border-dark-500 bg-dark-700 p-4 text-gray-300 text-xs">
    <button className="flex gap-2 w-full items-center text-sm text-white" onClick={()=>setOpen(!open)} aria-expanded={open}>
      <Activity size={17} className="text-teal-300"/> AI 可观测性
      <span className="text-gray-400 text-xs">调用链 · 延迟 · 成本 · 降级</span>
      <ChevronDown size={16} className={'ml-auto '+(open?'rotate-180':'')}/>
    </button>
    {open && <div className="mt-4 space-y-4">
      <div className="flex gap-2 items-center flex-wrap">
        <select aria-label="监控时段" value={minutes} className={field} onChange={e=>{setMinutes(+e.target.value);select(undefined)}}>
          {[15,60,360,1440,10080].map((n,i)=><option key={n} value={n}>{['15 分钟','1 小时','6 小时','24 小时','7 天'][i]}</option>)}
        </select>
        <select aria-label="请求状态" className={field} value={status} onChange={e=>{setStatus(e.target.value);select(undefined)}}>
          {Object.entries(statusNames).map(([k,v])=><option key={k} value={k}>{v}</option>)}
        </select>
        <form className="flex gap-1" onSubmit={e=>{e.preventDefault();reset();setTrace(input.trim().toLowerCase());setInput(input)}}>
          <input className={field+' w-48'} placeholder="32 位 Trace ID" value={input} pattern="[A-Fa-f0-9]{32}" required onChange={e=>setInput(e.target.value.trim())}/>
          <button className={field}>查找</button>
        </form>
        <button className="text-sky-300" onClick={reset}>清空筛选</button>
        <label className="ml-auto"><input type="checkbox" checked={auto} onChange={e=>setAuto(e.target.checked)}/> 每 15 秒刷新</label>
        <button aria-label="刷新监控" disabled={busy} onClick={()=>reload(x=>x+1)}><RefreshCw size={15} className={busy?'animate-spin':''}/></button>
      </div>
      {(route||group||trace) && <p className="text-sky-300 break-all">{route||group||trace}</p>}
      {error && <p role="alert" className="text-red-300">{error}</p>}
      {capacity && <details className="rounded-lg p-3 bg-dark-800">
        <summary className="cursor-pointer">并发与缓存 · 当前进程自启动以来</summary>
        <p className="my-2 break-all">数据库 {capacity.pool}</p>
        <div className="grid gap-2 sm:grid-cols-3">
          <span>任务线程 {capacity.workers}</span><span>MCP 权限池 {capacity.mcp_pools}</span>
          {Object.entries({cache_l1:'内存命中',cache_redis:'Redis 命中',cache_semantic:'语义命中',cache_miss:'缓存未命中',
            redis_error:'Redis 异常',mcp_started:'MCP 启动',mcp_reused:'MCP 复用',model_busy:'模型并发拒绝',
            model_throttled:'模型限流',circuit_opened:'触发熔断',circuit_rejected:'熔断拒绝',rate_limited:'用户限流',
            rag_saturated:'检索排队超时'}).map(([k,v])=><span key={k}>{v} {capacity.counters[k]??0}</span>)}
        </div>
      </details>}
      {data && !error && <>
        <p className="text-gray-400">{!data.enabled?'采集已关闭':data.available?'已启用':'SDK 未就绪，请检查后端依赖或配置'} · {data.otlp?'已配置 OTLP':'仅本地'} · 截至 {clock(data.end)}
          {data.limited?' · 仅统计最近 5000 条匹配记录':''} · 本进程写入失败 {data.lost} 次</p>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-2">
          {[
            ['请求与批次',data.count,'拒绝 '+data.rejected+' 次'],
            ['异常率',rate(data.errors,data.count),data.errors+' 次异常'],
            ['降级率',rate(data.degraded,data.count),data.degraded+' 次发生降级'],
            ['P95 延迟',ms(data.p95),'P50 '+ms(data.p50)+' · P99 '+ms(data.p99)],
            ['慢请求',data.slow,'≥ '+data.slow_ms+' ms'],
            ['模型调用',sum('calls'),'模型异常 '+sum('errors')+' 次'],
            ['已知 Token',(sum('inputs')+sum('outputs')).toLocaleString(),sum('unknown_usage')+' 次用量不完整'],
            ['已估费用',cny(sum('nano')),sum('unknown_cost')+' 次费用未知'],
          ].map(([label,note,sub])=><div key={label} className="bg-dark-800 p-3 rounded-lg">
            <div className="text-gray-400">{label}</div><div className="text-lg text-white tabular-nums py-1">{note}</div>
            <div className="text-gray-400">{sub}</div></div>)}
        </div>
        {data.count===0 ? <p className="py-6 text-center">当前范围内暂无记录。可在 AI 问答中完成一次查询后刷新。</p> : <>
          <div className="rounded-lg bg-dark-800 p-3">
            <p>调用频次 · 12 个等长时段 <span className="text-amber-300">橙色表示发生降级</span> · <span className="text-red-300">红色表示发生异常</span></p>
            <div className="flex gap-2 h-28 mt-3 items-end">
              {data.trend.map(b=><div className="flex-1 h-full flex flex-col justify-end items-center" key={b.start}
                title={new Date(b.start).toLocaleString()+' · P95 '+ms(b.p95)+' · 降级 '+b.degraded+' · 异常 '+b.errors}>
                <span>{b.count}</span><div className={'rounded-t w-full max-w-12 '+(b.errors?'bg-red-400':b.degraded?'bg-amber-400':'bg-teal-400')} style={{height:(85*b.count/max)+'%'}}/>
              </div>)}
            </div>
            <div className="flex justify-between text-gray-400 border-t border-dark-500 pt-1">
              <span>{new Date(data.start).toLocaleString()}</span><span>{new Date(data.end).toLocaleString()}</span>
            </div>
          </div>
          <div className="flex gap-2 flex-col md:flex-row">
            <Reasons title="降级事件" counts={data.fallbacks}/><Reasons title="异常原因" counts={data.failures}/>
          </div>
          {!!models.length && <div className="overflow-auto"><table className="w-full text-left whitespace-nowrap">
            <thead><tr>{['模型','调用 / 异常','输入 / 输出 Token','已估费用','未知费用次数'].map(h=><th className="pr-3 py-1" key={h}>{h}</th>)}</tr></thead>
            <tbody>{models.map(([m,v])=><tr key={m}><td className="py-1 pr-3">{m}</td><td>{v.calls} / {v.errors}</td>
              <td>{v.inputs} / {v.outputs}</td><td>{cny(v.nano)}</td><td>{v.unknown_cost}</td></tr>)}</tbody>
          </table></div>}
          <details><summary className="cursor-pointer text-sky-300">按接口筛选 · {data.routes.length} 条</summary>
            {data.routes.map(r=><button key={r.name} className="flex justify-between w-full py-1 hover:text-white"
              onClick={()=>{setRoute(r.name);select(undefined)}}>{r.name}<span>{r.count} 次 · P95 {ms(r.p95)}</span></button>)}
          </details>
          <h4>最近调用 · 最多展示 60 条</h4>
          <div className="max-h-64 overflow-auto">{data.records.map(r=><button key={r.id} onClick={()=>select(r.id)}
            className={'w-full grid grid-cols-[60px_1fr_60px_80px] gap-2 py-2 text-left border-b border-dark-500 hover:bg-dark-600 '+(selected===r.id?'bg-dark-600':'')}>
            <span>{clock(r.started)}</span><span className="truncate">{r.route} · {r.code || '批次'} · {r.trace.slice(0,10)}</span>
            <span className={r.status==='ok'?'text-teal-300':r.status==='error'?'text-red-300':'text-amber-300'}>{statusNames[r.status]}</span>
            <span className="text-right">{ms(r.duration)}</span>
          </button>)}</div>
          {selected && <div className="space-y-2">
            <div className="flex items-center gap-3">调用链详情
              {detail?.group_id && <button className="text-sky-300" onClick={()=>{reset();setGroup(detail.group_id!)}}>查看同一工作流</button>}
              <button className="ml-auto" aria-label="关闭详情" onClick={()=>select(undefined)}><X size={15}/></button>
            </div>
            {detailError?'链路不可用或已过期':detail?<Timeline op={detail}/>: '加载中…'}
          </div>}
        </>}
      </>}
    </div>}
  </section>
}
