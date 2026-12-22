import { useEffect, useState } from 'react'
import { ShieldCheck } from 'lucide-react'
import api from '../api'
import { useAuth } from '../contexts/AuthContext'
import AIChat from './AIChat'

type Account = { id:number; username:string; role:string; active:boolean; sessions:string[] }
type Policy = { users:Account[]; sessions:string[]; roles:Record<string,string[]>; risk:Record<string,string> }
type EventRow = { id:number; at:string; actor:number|null; role:string; target:number|null; operation:string; status:number; events:string; trace:string; tool:string; risk:string }
const roles:Record<string,string> = { user:'普通用户', sales:'销售', admin:'管理员', auditor:'审计员' }
const field = 'rounded bg-dark-900 text-gray-200 border border-dark-600 px-3 py-2'
const button = 'rounded px-3 py-2 bg-sky-500/15 text-sky-200 hover:bg-sky-500/30 disabled:opacity-40'

function Policies() {
  const { user } = useAuth()
  const [data,setData] = useState<Policy>()
  const [account,setAccount] = useState<Account>()
  const [message,setMessage] = useState('')
  const [busy,setBusy] = useState(false)
  const [search,setSearch] = useState('')
  async function load() {
    try { setData((await api.get<Policy>('/security/users')).data) }
    catch { setMessage('权限列表加载失败，请刷新重试') }
  }
  useEffect(()=>{ void load() },[])
  async function save() {
    if (!account) return
    const { id, role, active, sessions, username } = account
    if (!window.confirm('确认将 '+username+' 设为'+roles[role]+'，'+(active?'启用':'停用')+'账号？')) return
    setBusy(true)
    try {
      await api.put('/security/users/'+id,{role,active,sessions})
      setMessage('已保存，下一次请求生效')
      setAccount(undefined)
      await load()
    } catch { setMessage('未能保存，请核对角色与会话范围') }
    finally { setBusy(false) }
  }
  return <div className="mb-5 space-y-3 text-sm">
    <div className="flex flex-wrap items-center gap-2">
      <select aria-label="选择账号" className={field} disabled={busy} value={account?.id ?? ''} onChange={e=>{
        setAccount(data?.users.find(u=>u.id===Number(e.target.value))); setMessage(''); setSearch('')
      }}>
        <option value="">选择要管理的账号</option>
        {data?.users.map(u=><option key={u.id} disabled={u.id===user?.id} value={u.id}>#{u.id} {u.username} · {roles[u.role] ?? u.role} {!u.active?'（停用）':''}</option>)}
      </select>
      <button className={button} disabled={busy} onClick={()=>{setAccount(undefined); void load()}}>刷新账号</button>
      <span role="status" className="text-amber-300">{message}</span>
    </div>
    {account && data && <fieldset disabled={busy} className="space-y-3">
      <div className="flex gap-3 items-center flex-wrap">
        <select className={field} aria-label="角色" value={account.role} onChange={e=>setAccount({...account,role:e.target.value,
          sessions:['admin','auditor'].includes(e.target.value)?[]:account.sessions})}>
          {Object.keys(data.roles).map(r=><option key={r} value={r}>{roles[r]}</option>)}
        </select>
        <label><input type="checkbox" checked={account.active} onChange={e=>setAccount({...account,active:e.target.checked})}/> 启用账号</label>
        <span>{data.roles[account.role]?.join(' · ')}</span>
      </div>
      {['user','sales'].includes(account.role) && <>
        <div>授权微信会话 · 已选 {account.sessions.length} 项，未授权时无法查询知识库</div>
        <input className={field} placeholder="搜索会话 ID" value={search} onChange={e=>setSearch(e.target.value)}/>
        <div className="grid sm:grid-cols-2 gap-1 max-h-44 overflow-auto">
          {Array.from(new Set([...account.sessions,...data.sessions])).filter(s=>s.includes(search)).map(s=>
            <label key={s} className="break-all"><input type="checkbox" checked={account.sessions.includes(s)}
              onChange={e=>setAccount({...account,sessions:e.target.checked?[...account.sessions,s]:account.sessions.filter(x=>x!==s)})}/> {s}</label>)}
        </div>
      </>}
      <button className={button} onClick={save}>保存权限</button>
    </fieldset>}
    <p className="text-xs text-gray-400">普通用户可调用低风险工具，销售额外获准金额计算。审计员只读安全日志。管理员可访问全部知识库及后台数据。</p>
  </div>
}

export default function SecurityPanel() {
  const { user } = useAuth()
  const [rows,setRows] = useState<EventRow[]>([])
  const [trace,setTrace] = useState('')
  const [actor,setActor] = useState('')
  const [incidents,setIncidents] = useState(true)
  const [error,setError] = useState(false)
  const [more,setMore] = useState(false)
  async function load(before?:number, selectedTrace?:string) {
    try {
      const r = await api.get<EventRow[]>('/security/events',{params:selectedTrace ? {trace:selectedTrace} : {trace:trace.trim()||undefined,actor:actor||undefined,incidents,before}})
      setRows(old=>before?[...old,...r.data]:r.data)
      setMore(r.data.length===50)
      setError(false)
    } catch { setError(true) }
  }
  useEffect(()=>{void load()},[incidents])
  return <section className="my-4 min-w-0 rounded-xl bg-dark-800 p-4 text-gray-200 border border-dark-600">
    <h3 className="font-semibold mb-4 flex items-center gap-2"><ShieldCheck size={18} className="text-emerald-400"/>安全与权限治理</h3>
    {user?.role==='admin' && <Policies/>}
    <form className="flex items-center gap-2 flex-wrap text-xs" onSubmit={e=>{e.preventDefault(); void load()}}>
      <input className={field+' w-28'} type="number" min="1" placeholder="用户 ID" value={actor} onChange={e=>setActor(e.target.value)}/>
      <input className={field+' w-64'} placeholder="Trace ID" value={trace} onChange={e=>setTrace(e.target.value)}/>
      <label><input type="checkbox" checked={incidents} onChange={e=>setIncidents(e.target.checked)}/> 仅安全事件</label>
      <button className={button}>查询日志</button>
    </form>
    <div className="max-h-80 overflow-auto mt-3">
      {error ? <p role="alert">无法加载审计日志</p> : !rows.length ? <p className="text-xs">暂无符合条件的记录</p> :
        rows.map(r=><div key={r.id} className="py-2 border-t border-dark-600 text-xs flex gap-2 flex-wrap">
          <time>{new Date(r.at+'Z').toLocaleString()}</time><span>{r.actor?'#'+r.actor+' '+r.role:'匿名'} {r.target && '→ #'+r.target}</span>
          <span>{r.operation} · {r.status}</span>{r.tool && <span>{r.tool} / {r.risk}</span>}
          <strong className="text-amber-300 break-all">{r.events}</strong>
          <button title="查看此链路" className="text-sky-300 font-mono break-all" onClick={()=>{setTrace(r.trace);setActor('');if(incidents) setIncidents(false); else void load(undefined,r.trace)}}>{r.trace}</button>
        </div>)}
    </div>
    {more && rows.length>0 && <button className={button} onClick={()=>load(rows[rows.length-1].id)}>加载更早记录</button>}
  </section>
}

export function RestrictedWorkspace() {
  const {user,logout}=useAuth()
  const [sessions,setSessions]=useState<string[]>()
  const [scope,setScope]=useState('')
  const [failed,setFailed]=useState(false)
  useEffect(()=>{
    if(user?.role!=='auditor') api.get('/security/me').then(({data})=>{
      setScope(data.sessions[0]||''); setSessions(data.sessions)
    }).catch(()=>setFailed(true))
  },[user?.id])
  return <main className="h-screen flex flex-col bg-dark-950 text-gray-200">
    <header className="p-3 flex items-center flex-wrap gap-3 text-sm">
      <strong>{user?.username} · {roles[user?.role||'']}</strong>
      {sessions && sessions.length>0 && <select className={field} aria-label="授权会话" value={scope} onChange={e=>setScope(e.target.value)}>
        {sessions.map(s=><option key={s}>{s}</option>)}
      </select>}
      <button className={button+' ml-auto'} onClick={logout}>退出登录</button>
    </header>
    {user?.role==='auditor'? <SecurityPanel/> : scope ? <AIChat key={scope} sessionId={scope} onClose={logout}/> :
      <p className="m-auto">{failed?'权限加载失败，请重新登录':sessions?'暂无可用知识库，请联系管理员授权会话后刷新。':'正在读取权限…'}</p>}
  </main>
}
