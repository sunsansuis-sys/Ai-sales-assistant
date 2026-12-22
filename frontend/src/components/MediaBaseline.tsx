import { useState } from 'react'
import api from '../api'

const path = '/admin/media/baselines'
const strategies: Record<string,string> = {
  text_only:'仅文本', bm25:'BM25', vector:'向量', hybrid:'混合', rerank:'混合精排',
}
const suites = { basic:'基础问题', challenge:'口语与条件', noisy:'模拟识别错误' }
const actions: Record<string,string> = { answer:'直接回答', human:'转人工', clarify:'追问' }
const pct = (x:number) => (100*x).toFixed(1) + '%'
const btn = 'px-3 py-1.5 rounded bg-dark-500 disabled:opacity-50 hover:text-white'
interface Meta { id:string; fingerprint:string; created:string }
interface Metric {
  positive:number; negative:number; recall:number; mrr:number; correct_citation:number
  supported:number; corrupted_citations:number; abstain:number; p95_ms:number
}
interface Case {
  question:string; gold:number|null
  runs:Record<string,{ ranking:number[]; cited:number[]; supported:boolean; corrupted_cited:number[] }>
}
interface Report extends Meta {
  documents:Record<number,{ reference:string; noisy:string }>
  runs:Record<string,{ metrics:Record<string,Metric>; cases:Case[] }>
  local:{
    recognition:{file:string; engine?:string; failure?:string; cer:number; fields_exact:boolean; ms:number}[]
    decisions:{case:number; question:string; actual:string; expected:string; correct:boolean}[]
  }
}

function download(report:Report) {
  const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}))
  const link=document.createElement('a')
  link.href=url
  link.download='media-'+report.id+'.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url),1000)
}

export default function MediaBaseline() {
  const [history,setHistory]=useState<Meta[]>([])
  const [report,setReport]=useState<Report>()
  const [suite,setSuite]=useState('noisy')
  const [strategy,setStrategy]=useState('rerank')
  const [all,setAll]=useState(false)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  async function load(action:'list'|'run'|'open', id?:string) {
    setBusy(true)
    setError('')
    try {
      if (action==='run') {
        const {data}=await api.post<Report>(path,null,{timeout:375000})
        setReport(data)
        setHistory(prev=>[data,...prev].slice(0,20))
        return
      }
      if (action==='list') {
        const {data}=await api.get<Meta[]>(path)
        setHistory(data)
        id=data[0]?.id
      }
      setReport(id ? (await api.get<Report>(path+'/'+id)).data : undefined)
    } catch (e) {
      const message=(e as {response?:{data?:{detail?:unknown}}}).response?.data?.detail
      setError(typeof message==='string'?message:'无法读取评测结果，请检查后端服务')
    } finally { setBusy(false) }
  }
  const run=report?.runs[suite]
  const rows=run?.cases.filter(c=>all || !c.runs[strategy].supported) || []
  return <details className="mt-3 text-xs border-t border-dark-500 pt-3"
    onToggle={e=>{if(e.target===e.currentTarget && e.currentTarget.open && !busy && !history.length) void load('list')}}>
    <summary className="cursor-pointer text-sm text-sky-300">离线评测与错误分析</summary>
    <div className="space-y-3 mt-3">
      <p>仅使用合成资料和本地模型。实际识别与检索实验分别计分，不调用云端服务。</p>
      <div className="flex flex-wrap gap-2 items-center">
        <button type="button" disabled={busy} className={btn} onClick={()=>load('run')}>{busy?'处理中…':'运行离线评测'}</button>
        {history.length>0 && <select className="bg-dark-800 p-2" disabled={busy} value={report?.id || ''}
          onChange={e=>load('open',e.target.value)}>{history.map(h=>
            <option key={h.id} value={h.id}>{new Date(h.created).toLocaleString()} · {h.fingerprint.slice(0,8)}</option>)}</select>}
        {report && <button type="button" className={btn} onClick={()=>download(report)}>导出 JSON</button>}
      </div>
      {error && <p role="alert" className="text-amber-300">{error}</p>}
      {report && run && <>
        <div className="grid gap-2 md:grid-cols-2">
          {report.local.recognition.map(r=><div key={r.file} className="bg-dark-800 p-3 rounded">
            {r.file} · {r.engine} · {r.ms} ms
            <div className="mt-1 text-sky-200">{r.failure ? (r.failure==='fixture_unavailable'?'缺少合成素材，请先执行 scripts/check-media.ps1':r.failure)
              : '字符错误率 '+pct(r.cer)+' · '+(r.fields_exact?'字段一致':'字段需复核')}</div>
          </div>)}
        </div>
        <details><summary className="cursor-pointer">本地决策命中 {report.local.decisions.filter(d=>d.correct).length} / {report.local.decisions.length}</summary>
          {report.local.decisions.map(d=><p key={d.case} className={d.correct?'mt-1':'mt-1 text-amber-300'}>
            {d.question} · 预期{actions[d.expected]} · 实际{actions[d.actual] || '不可用'}</p>)}
        </details>
        <div className="flex flex-wrap gap-2">{Object.entries(suites).map(([k,v])=>
          <button type="button" key={k} aria-pressed={suite===k} onClick={()=>setSuite(k)}
            className={suite===k?'px-3 py-1.5 rounded bg-sky-900 text-white':btn}>{v}</button>)}</div>
        {suite==='noisy' && <p className="text-amber-200">人为改错 12 条媒体事实，模拟金额、单位、责任方等识别错误。这不是本地模型的实测错误率。</p>}
        <p>18 道正例按来源编号与事实分别计分，4 道无答案题统计拒答。事实命中要求引用编号正确且内容未被改错。</p>
        <div className="overflow-auto"><table className="w-full text-left whitespace-nowrap">
          <thead><tr>{['策略','Recall@3','MRR@3','来源命中','事实命中','拒答率','P95'].map(k=><th className="pr-4 py-2" key={k}>{k}</th>)}</tr></thead>
          <tbody>{Object.entries(run.metrics).map(([k,m])=><tr key={k} className={k===strategy?'bg-sky-900/40 text-white':''}>
            <td><button type="button" className="text-sky-300 py-2 pr-3 underline" onClick={()=>setStrategy(k)}>{strategies[k]}</button></td>
            <td>{pct(m.recall)}</td><td>{m.mrr.toFixed(3)}</td><td>{pct(m.correct_citation)}</td>
            <td className={m.supported<m.correct_citation?'text-amber-300':''}>{pct(m.supported)}</td>
            <td>{pct(m.abstain)}</td><td>{m.p95_ms} ms</td>
          </tr>)}</tbody>
        </table></div>
        <div className="flex gap-4"><strong>{strategies[strategy]} · {all?'全部问题':'未通过'} {rows.length} 条</strong>
          <label><input type="checkbox" checked={all} onChange={e=>setAll(e.target.checked)} /> 显示全部</label></div>
        <div className="max-h-64 overflow-auto space-y-2">{rows.map(c=>{
          const r=c.runs[strategy]
          return <div key={c.question} className="rounded bg-dark-800 p-3 space-y-1">
            <p className={r.supported?'text-emerald-300':'text-amber-200'}>{c.question} · {r.supported?'通过':r.corrupted_cited.length?'引用了错误内容':r.cited.length?'引用不匹配':'未能回答'}</p>
            <p>预期 {c.gold ?? '拒答'} · 排名 {r.ranking.join(' / ') || '无'} · 引用 {r.cited.join(' / ') || '无'}</p>
            {c.gold && <p>参考 · {report.documents[c.gold].reference}</p>}
            {r.cited.map(n=><p key={n}>引用 · {report.documents[n][suite==='noisy'?'noisy':'reference']}</p>)}
          </div>
        })}</div>
      </>}
    </div>
  </details>
}
