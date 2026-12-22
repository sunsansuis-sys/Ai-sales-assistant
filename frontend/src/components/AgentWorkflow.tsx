import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Check, Loader2, Play, RefreshCw, Workflow } from 'lucide-react'
import api from '../api'
import { actions, states, summary, canRetry } from '../agentWorkflow'
import RetrievalSources, { type RetrievalTrace, type KnowledgeSource } from './RetrievalSources'

type Mode = 'local' | 'mcp' | 'auto'
const modes: Record<Mode,string> = {auto:'MCP 优先，故障时本地计算',mcp:'仅使用 MCP',local:'本地函数'}
const reasons: Record<string,string> = {disabled:'服务已停用',timeout:'连接超时',contract:'工具契约不匹配',transport:'通信失败',server:'工具服务异常'}
type Catalog = {
  server:string; protocol:string; version:string; transport:string
  tools:{name:string;risk:string;description:string;example:Record<string,string>;inputSchema:object;outputSchema:object}[]
}
type Step = {
  tool_mode?:Mode; transport?:'local'|'mcp'; fallback?:string; error?:string
  kind: string; text: string; deps: number[]; attempts: number; elapsed_ms: number
  state: string; answer: string; retrieval?: RetrievalTrace; sources?: KnowledgeSource[]
}
type Run = {
  id: string; revision: number; state: string; steps: Step[]; completed: number
  elapsed_ms: number; retries: number; recoverable: boolean; max_attempts: number
}
type Metrics = {
  total: number; completed: number; finished: number; p95_ms: number | null
  states: Record<string,number>
  routes: Record<string,{planned:number;executed:number;done:number;retried:number;recovered:number}>
}
type Recent = { id: string; title: string; state: string }
const examples = [
  ['实付与预算', '商品小计128元，运费6元，满120减15；预算120元够吗？然后算2027年2月26日发货，次日起算3个工作日是哪天？'],
  ['两单比较', '第一单商品128元，运费6元，满120减15；第二单商品125元包邮；比较两单哪单更便宜？'],
  ['查政策与算尺寸', '质量问题退货运费谁承担？360毫米等于多少米？货梯门高2.10米，展板高2.05米，底托10厘米，放得下吗？'],
  ['补充条件', '商品小计88元，实付多少钱？预算90元够吗？2.35米换算成厘米'],
]
const btn = 'inline-flex items-center gap-1.5 rounded-lg px-3 py-2 bg-dark-600 hover:bg-dark-500 disabled:opacity-40'
const primary = btn + ' text-sky-200 ring-1 ring-sky-500/40'
const path = '/agent/runs'

export default function AgentWorkflow({ sessionId, back }: {sessionId?:string; back:()=>void}) {
  const [mode,setMode] = useState<Mode>('auto')
  const [catalog,setCatalog] = useState<Catalog>()
  const [checking,setChecking] = useState(false)
  const [connectionError,setConnectionError] = useState('')
  async function discover() {
    setChecking(true)
    setConnectionError('')
    setCatalog(undefined)
    try {
      setCatalog((await api.get<Catalog>('/agent/mcp/tools',{timeout:135000})).data)
    } catch (e) {
      const detail=(e as {response?:{data?:{detail?:unknown}}}).response?.data?.detail
      setConnectionError(typeof detail==='string'?detail:'MCP 工具发现失败，请检查服务是否可用。')
    } finally { setChecking(false) }
  }
  const [question, setQuestion] = useState('')
  const [run, setRun] = useState<Run>()
  const [metrics, setMetrics] = useState<Metrics>()
  const [recent, setRecent] = useState<Recent[]>([])
  const [edits, setEdits] = useState<Record<number,string>>({})
  const [busy, setBusy] = useState(false)
  const [active, setActive] = useState(-1)
  const [error, setError] = useState('')
  const stop = useRef(false)
  const [pausing, setPausing] = useState(false)

  async function history() {
    try {
      const [list, stats] = await Promise.all([api.get<Recent[]>(path), api.get<Metrics>('/agent/metrics')])
      setRecent(list.data)
      setMetrics(stats.data)
    }
    catch { setError('任务记录读取失败，请检查登录状态。') }
  }
  useEffect(() => { void history(); return () => { stop.current = true } }, [])
  useEffect(() => {
    if (!run || busy || run.state !== 'running' || run.recoverable) return
    const timer = window.setTimeout(() => { void request('open',run.id) }, 3000)
    return () => window.clearTimeout(timer)
  }, [run, busy])

  async function request(action: string, id?: string, index?: number) {
    if (busy) return
    stop.current = false
    setPausing(false)
    setBusy(true)
    setError('')
    try {
      if (action === 'create' || action === 'open') {
        const r = action === 'create'
          ? await api.post<Run>(path, { question, tool_mode:mode, session_id: sessionId || null })
          : await api.get<Run>(path + '/' + id)
        setRun(r.data)
        setEdits({})
      } else if (run) {
        let current = run
        do {
          const command = action === 'all' ? 'advance' : action
          if (command === 'advance') setActive(current.steps.findIndex(s => s.state === 'pending'))
          const replacement = index != null && current.steps[index].state === 'clarify' ? edits[index] : undefined
          const r = await api.post<Run>(path + '/' + current.id, {
            action: command, revision: current.revision, index, replacement,
          }, { timeout: 180000 })
          current = r.data
          setRun(current)
        } while (action === 'all' && current.state === 'ready' && !stop.current)
      }
    } catch (e: unknown) {
      const detail = (e as {response?:{data?:{detail?:unknown}}})?.response?.data?.detail
      setError(typeof detail === 'string' ? detail : '请求未确认，请刷新任务核对进度后继续。')
    } finally {
      setBusy(false)
      setActive(-1)
      setPausing(false)
      void history()
    }
  }

  return <div className="flex flex-1 flex-col min-w-0 h-full bg-dark-800 text-gray-200 text-sm">
    <header className="flex items-center gap-3 p-4 border-b border-dark-600">
      <button disabled={busy} className={btn} onClick={back}><ArrowLeft size={15}/>返回问答</button>
      <h2 className="font-semibold flex items-center gap-2"><Workflow size={18} className="text-sky-300"/>销售 Agent</h2>
    </header>
    <main className="overflow-y-auto min-h-0 p-4 sm:p-6">
      <div className="max-w-4xl mx-auto space-y-4">
        <div className="flex gap-2 flex-wrap">
          <select aria-label="最近的任务" className="flex-1 min-w-0 bg-dark-700 p-2 rounded-lg" disabled={busy}
            value={run?.id || ''} onChange={e => { if (e.target.value) void request('open',e.target.value) }}>
            <option value="">最近 30 个任务</option>
            {recent.map(r => <option key={r.id} value={r.id}>{states[r.state]} · {r.title}</option>)}
          </select>
          {run && <button className={btn} disabled={busy} onClick={() => request('open',run.id)}><RefreshCw size={14}/>刷新</button>}
          {run && <button className={btn} disabled={busy} onClick={() => { setRun(undefined); setQuestion(''); setError('') }}>新任务</button>}
        </div>
        <details className="rounded-xl bg-dark-700 p-4 text-xs text-gray-300">
          <summary className="cursor-pointer text-sm">MCP 工具目录 · 本机 stdio</summary>
          <p className="my-3 text-gray-400">连接随项目提供的只读服务，获取可用工具与参数定义。仅传递单步计算问题和必要的实付金额，知识检索仍由项目内的 RAG 处理。</p>
          <button className={btn} disabled={busy || checking} onClick={discover}>{checking?'正在连接…':'连接并发现工具'}</button>
          {connectionError && <p role="alert" className="text-amber-300 mt-2">{connectionError}</p>}
          {catalog && <>
            <p className="my-3 text-emerald-300">{catalog.server} v{catalog.version} · 协议 {catalog.protocol} · {catalog.tools.length} 项已验证</p>
            <div className="grid gap-2 sm:grid-cols-2">
              {catalog.tools.map(t=><div key={t.name} className="p-3 bg-dark-800 rounded-lg space-y-2">
                <strong>{actions[t.name]} · {t.name} · {t.risk==='low'?'低风险':'中风险'}</strong>
                <p className="text-gray-400">{t.description}</p>
                {!run && <button className="text-sky-300" onClick={()=>setQuestion(
                  t.name==='budget' ? '商品小计119元包邮；'+t.example.question :
                  t.name==='compare_orders' ? '第一单商品119元包邮；第二单商品125元包邮；'+t.example.question : t.example.question
                )}>填入示例</button>}
                <details><summary className="cursor-pointer">参数与返回结构</summary>
                  <pre className="mt-2 max-h-56 overflow-auto text-xs">{JSON.stringify({example:t.example,input:t.inputSchema,output:t.outputSchema},null,2)}</pre>
                </details>
              </div>)}
            </div>
          </>}
        </details>
        {metrics && <details className="rounded-xl bg-dark-700 p-4 text-xs text-gray-300">
          <summary className="cursor-pointer text-sm">我的执行统计 · 最近 {metrics.total} 个任务</summary>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 my-3">
            <span>完成率 {metrics.finished ? (100 * metrics.completed / metrics.finished).toFixed(1) + '%' : '—'} ({metrics.completed}/{metrics.finished})</span>
            <span>待处理 {metrics.states.waiting || 0}</span>
            <span>已取消 {metrics.states.cancelled || 0}</span>
            <span>步骤 P95 {metrics.p95_ms == null ? '—' : metrics.p95_ms + ' ms'}</span>
          </div>
          {metrics.total > 0 && <div className="overflow-x-auto"><table className="w-full whitespace-nowrap text-right">
            <thead><tr><th className="text-left">任务类型</th><th>计划</th><th>已执行</th><th>成功</th><th>重试后成功 / 重试</th></tr></thead>
            <tbody>{Object.entries(metrics.routes).map(([k,v]) =>
              <tr key={k} className="border-t border-dark-500"><td className="text-left py-2">{actions[k]}</td>
                <td>{v.planned}</td><td>{v.executed}</td><td>{v.done}</td><td>{v.recovered} / {v.retried}</td></tr>)}</tbody>
          </table></div>}
          <p className="mt-2 text-gray-400">完成率仅统计已结束且未取消的任务。步骤耗时包含重试，不含用户等待。拒绝执行不会记为成功。</p>
        </details>}
        {error && <p role="alert" className="text-amber-300">{error}</p>}
        {!run ? <>
          <h3 className="text-xl font-semibold text-white pt-4">需要我处理哪些销售问题？</h3>
          <p className="text-sm text-gray-400">每项用分号或换行分开，最多 8 项。先预览计划，再执行查询和计算。不会修改订单或付款。</p>
          <div className="flex gap-2 flex-wrap">{examples.map(([title,text]) =>
            <button key={title} className={btn} onClick={() => setQuestion(text)}>{title}</button>)}</div>
          <label className="flex items-center gap-3 text-xs text-gray-300">计算工具
            <select className="rounded-lg bg-dark-700 p-2" disabled={busy} value={mode}
              onChange={e=>setMode(e.target.value as Mode)}>
              {Object.entries(modes).map(([k,v])=><option key={k} value={k}>{v}</option>)}
            </select>
          </label>
          <textarea aria-label="销售任务" className="w-full bg-dark-700 rounded-xl p-4 leading-6" rows={5}
            placeholder={examples[0][1]} maxLength={1600} value={question} onChange={e => setQuestion(e.target.value)} />
          <p className="text-xs text-gray-400">任务和结果会保存在当前账号下。请勿输入个人资料。知识查询沿用已配置的模型服务及{sessionId ? '当前会话范围' : '全部知识库'}。</p>
          <button disabled={busy || !question.trim()} className={primary} onClick={() => request('create')}>生成执行计划</button>
        </> : <>
          <section className="rounded-xl bg-dark-700 p-4 space-y-3">
            <div className="flex flex-wrap justify-between gap-2" aria-live="polite">
              <strong>{busy && active >= 0 ? '执行中' : states[run.state]}</strong>
              <span className="text-gray-400 tabular-nums">完成 {run.completed} / {run.steps.length} · 执行 {run.elapsed_ms} ms · 重试 {run.retries} 次</span>
            </div>
            <div className="flex gap-1">{run.steps.map((s,i) => <div key={i} className={'flex-1 h-1.5 rounded ' +
              (s.state === 'done' ? 'bg-emerald-400' : i === active || s.state === 'running' ? 'bg-sky-400' :
                ['failed','clarify','rejected'].includes(s.state) ? 'bg-amber-400' : 'bg-dark-500')} />)}</div>
            <div className="flex gap-2 flex-wrap">
              {run.state === 'ready' && <>
                <button className={primary} disabled={busy} onClick={() => request('all')}><Play size={14}/>连续执行</button>
                <button className={btn} disabled={busy} onClick={() => request('advance')}>执行下一步</button>
              </>}
              {busy && active >= 0 && <button className={btn} disabled={pausing} onClick={() => { stop.current = true; setPausing(true) }}>{pausing ? '本步完成后暂停' : '暂停'}</button>}
              {run.recoverable && <button className={primary} disabled={busy} onClick={() => request('recover')}>恢复中断的步骤</button>}
              {['ready','running','waiting'].includes(run.state) && <button className={btn} disabled={busy} onClick={() => request('cancel')}>取消任务</button>}
            </div>
          </section>
          <ol className="space-y-3">
            {run.steps.map((s,i) => {
              const running = active === i || s.state === 'running'
              const retry = canRetry(s.state,s.attempts,run.max_attempts,run.state)
              return <li key={i} className="bg-dark-700 rounded-xl p-4 space-y-2">
                <div className="flex gap-2 items-center flex-wrap">
                  <span className="rounded-full w-6 h-6 flex items-center justify-center bg-dark-500">{i+1}</span>
                  <strong>{actions[s.kind]}</strong>
                  {s.deps.length > 0 && <span className="text-gray-400 text-xs">依赖步骤 {s.deps.map(x => x+1).join('、')}</span>}
                  <span className="ml-auto text-xs text-gray-400">{s.attempts} 次 · {s.elapsed_ms} ms</span>
                  <span className={'flex items-center gap-1 ' + (running ? 'text-sky-300' : s.state === 'done' ? 'text-emerald-300' : 'text-amber-200')}>
                    {running ? <Loader2 className="animate-spin" size={15}/> : s.state === 'done' && <Check size={15}/>}
                    {running ? '执行中' : states[s.state]}
                  </span>
                </div>
                {s.kind!=='knowledge' && s.kind!=='clarify' && s.kind!=='unsupported' &&
                  <p className={s.fallback || s.state==='failed' ? 'text-amber-300 text-xs':'text-sky-300 text-xs'}>
                    {s.transport ? (s.transport==='mcp'?'MCP · '+s.kind:'本地函数') : modes[s.tool_mode || 'local']}
                    {s.fallback && ' · 已降级，'+(reasons[s.fallback] || s.fallback)}
                    {s.error?.startsWith('mcp_') && ' · '+reasons[s.error.slice(4)]}
                  </p>}
                <p className="text-gray-400 break-words">{s.text}</p>
                {s.answer && <p className="whitespace-pre-wrap leading-6">{s.answer}</p>}
                {s.retrieval && <RetrievalSources trace={s.retrieval} sources={s.sources || []}/>}
                {retry && <div className="flex gap-2 flex-wrap">
                  {s.state === 'clarify' && <input className="flex-1 min-w-0 bg-dark-800 rounded p-2" aria-label={'补充步骤' + (i+1)}
                    placeholder="重写这一步的完整问题" value={edits[i] || ''} maxLength={1600}
                    onChange={e => setEdits({...edits,[i]:e.target.value})}/>}
                  <button disabled={busy || (s.state === 'clarify' && !edits[i]?.trim())} className={btn}
                    onClick={() => request('retry',undefined,i)}>{s.state === 'clarify' ? '更新步骤' : '重新排队'}</button>
                </div>}
                {['failed','clarify'].includes(s.state) && s.attempts >= run.max_attempts && <p>已达尝试上限，请新建任务。</p>}
              </li>
            })}
          </ol>
          {run.completed > 0 && <section className="p-4 rounded-xl border border-dark-500">
            <h3 className="font-semibold mb-2">结果汇总</h3>
            <p className="whitespace-pre-wrap leading-7">{summary(run.steps)}</p>
          </section>}
        </>}
      </div>
    </main>
  </div>
}
