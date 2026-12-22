import {useState} from 'react'
import api from '../api'

type Release = {
  environment:string
  build:string
  profile:string
  fingerprint:string
  schema:string
  started_at?:string
  prompts:Record<string,string>
  config:Record<string,string|number|boolean>
}
type Result = {current:Release; history:Release[]}

function fields(v:Release):Record<string,unknown> {
  return {build:v.build,profile:v.profile,schema:v.schema,...v.config,
    ...Object.fromEntries(Object.entries(v.prompts).map(([k,h])=>['prompt.'+k,h]))}
}

export default function ReleasePanel(){
  const [data,setData]=useState<Result>()
  const [failed,setFailed]=useState(false)
  const [index,setIndex]=useState(0)
  async function refresh(){
    try {
      const result=(await api.get<Result>('/admin/releases')).data
      const previous=result.history.findIndex(h=>h.fingerprint!==result.current.fingerprint)
      setIndex(Math.max(0,previous))
      setData(result)
      setFailed(false)
    } catch { setFailed(true) }
  }
  const current=data?.current
  const previous=data?.history[index]
  const left=previous?fields(previous):{}
  const right=current?fields(current):{}
  const changes=[...new Set([...Object.keys(left),...Object.keys(right)])].filter(k=>left[k]!==right[k])
  return <details className="my-4 rounded-xl border border-dark-600 bg-dark-800 p-4 text-gray-200 text-sm"
    onToggle={event=>{if(event.currentTarget.open) void refresh()}}>
    <summary className="cursor-pointer font-semibold">部署版本与配置变更</summary>
    {failed?<p role="alert">无法加载版本记录，请检查管理权限。</p>:current && <div className="mt-3 space-y-3">
      <p>当前环境 {current.environment} · 构建 {current.build} · 配置 {current.profile} · 数据库 {current.schema}</p>
      <code className="text-sky-300 break-all">{current.fingerprint}</code>
      <p>对比启动记录 <select className="bg-dark-900 p-2 max-w-full" value={index} onChange={e=>setIndex(Number(e.target.value))}>
        {data.history.map((r,i)=><option key={i} value={i}>{r.started_at} UTC · {r.build} · {r.profile} · {r.fingerprint.slice(0,12)}</option>)}
      </select></p>
      {!changes.length && <p>与所选记录的配置一致</p>}
      {changes.map(k=><div className="break-all" key={k}><b>{k}</b> · {String(left[k]??'—')} → {String(right[k]??'—')}</div>)}
      <details><summary className="cursor-pointer">当前模型、Prompt 摘要与系统配置</summary>
        <pre className="text-xs overflow-auto p-2">{JSON.stringify(right,null,2)}</pre></details>
    </div>}
  </details>
}
