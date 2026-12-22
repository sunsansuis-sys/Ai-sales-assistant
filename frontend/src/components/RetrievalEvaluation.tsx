import { useState } from 'react'
import { runRetrievalDemo } from '../api'
import { columns, names, outcome, parseReport, strategies, type Report } from '../retrievalReport'

const titles = ['Hit', 'Recall', 'Precision', 'MRR', 'nDCG', '负例空召回', 'P50 ms', 'P95 ms']
const control = 'rounded-lg bg-dark-600 px-3 py-2 text-sm text-gray-200 disabled:opacity-50'
const signed = (x: number) => (x > 0 ? '+' : '') + x.toFixed(4)

function download(report: Report) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }))
  link.download = 'retrieval-k' + report.k + '-' + report.dataset_sha256.slice(0, 8) + '.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

function Results({ data }: { data: Report }) {
  const [group, setGroup] = useState('')
  const [filter, setFilter] = useState('')
  const [limit, setLimit] = useState(20)
  const table = group ? data.groups[group] : data.summary
  const cases = data.cases.filter(c => !group || c.group === group)
  const shown = cases.filter(c => !filter || outcome(c) === filter)
  return (
    <div className="mt-5 space-y-4 text-sm text-gray-300">
      <div className="flex flex-wrap items-center gap-3">
        <b className="text-sky-300">{data.demo ? '合成集 · 离线演示' : '业务库报告'} · Top {data.k}</b>
        <span>{data.vectors} / {data.documents} 条有向量</span>
        <span>{data.parameters.embedding} · {data.parameters.reranker === 'local' ? '本地精排' : data.parameters.reranker}</span>
        <button className="ml-auto text-sky-300" onClick={() => download(data)}>下载 JSON</button>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <select className={control} aria-label="场景分组" value={group}
          onChange={e => { setGroup(e.target.value); setFilter(''); setLimit(20) }}>
          <option value="">全部场景</option>
          {Object.keys(data.groups).map(g => <option key={g}>{g}</option>)}
        </select>
        <span>正例 {table.bm25.positive} · 负例 {table.bm25.negative}</span>
        <span className="text-xs text-gray-400">评测集 {data.dataset_sha256.slice(0, 10)} · 知识库 {data.corpus_sha256.slice(0, 10)}</span>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full whitespace-nowrap text-right tabular-nums">
          <thead><tr className="text-xs text-gray-400">
            <th className="py-2 text-left">检索策略</th>
            {titles.map(t => <th className="pl-4" key={t}>{t}</th>)}
          </tr></thead>
          <tbody>{strategies.map(s => <tr key={s} className="border-t border-dark-500">
            <td className="py-3 text-left">{names[s]}</td>
            {table[s].issues > 0 ? <td colSpan={8} className="text-amber-300">{table[s].issues} 题异常，本组不可比较</td>
              : columns.map(col => {
                const value = table[s][col]
                const best = col === 'ndcg' && value != null && value > 0 && strategies.every(t => (table[t][col] ?? 0) <= value)
                return <td key={col} className={best ? 'font-bold text-emerald-300' : ''}>
                  {value == null ? '—' : value.toFixed(col.endsWith('_ms') ? 2 : 4)}
                </td>
              })}
          </tr>)}</tbody>
        </table>
      </div>
      <p className="text-xs text-gray-400">排名指标按正例在 Top {data.k} 内计算。负例只看空召回率。耗时含检索与启用的精排，不含建索引和共享的查询向量化。</p>
      {!group && data.comparisons.length > 0 && (
        <div className="rounded-lg bg-dark-800 p-4 space-y-2 text-xs">
          <h4 className="text-sm font-medium text-white">正例配对比较 · nDCG 变化与 95% 置信区间</h4>
          {data.comparisons.map(p => (
            <div key={p.baseline + p.target} className="flex flex-wrap gap-x-4 gap-y-1 tabular-nums">
              <span className="w-48">{names[p.baseline]} → {names[p.target]}</span>
              <span className="w-20">{signed(p.delta)}</span>
              <span className="w-44">{p.ci ? '[' + p.ci.map(signed).join(', ') + ']' : '样本不足'}</span>
              <span>{p.wins} 胜 / {p.ties} 平 / {p.losses} 负</span>
            </div>
          ))}
          <p className="text-gray-400">区间包含 0 时，现有样本不足以确认稳定提升或下降。</p>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <h4 className="font-medium text-white">逐题分析 · {shown.length} 题</h4>
        <select className={control} aria-label="精排效果筛选" value={filter}
          onChange={e => { setFilter(e.target.value); setLimit(20) }}>
          <option value="">全部结果</option>
          {[...new Set(cases.map(outcome))].map(v => <option key={v}>{v}</option>)}
        </select>
      </div>
      <div className="space-y-1.5">
        {shown.slice(0, limit).map(c => (
          <details key={c.id} className="bg-dark-800 rounded-lg p-3">
            <summary className="cursor-pointer break-words">
              <span className="mr-3 text-sky-300">{outcome(c)}</span>
              <span className="mr-3 text-gray-400">{c.group} · {c.id}</span>{c.query}
            </summary>
            <p className="my-3 text-xs text-emerald-300">标注来源及等级　{Object.entries(c.relevant).map(([doc, grade]) => doc + ' (' + grade + ')').join('　') || '应为空'}</p>
            {strategies.map(s => {
              const run = c.runs[s]
              return <div key={s} className="flex flex-wrap gap-2 py-1.5 text-xs">
                <b className="w-24">{names[s]}</b>
                <span className="text-gray-400">词 {run.bm25_hits} / 向量 {run.vector_hits} / 可用 {run.eligible}</span>
                {run.warnings.length > 0 && <span className="text-amber-300">{run.warnings.join(' · ')}</span>}
                {run.ranking.length ? run.ranking.map((doc, i) =>
                  <code key={i} className={c.relevant[doc] ? 'text-emerald-300' : 'text-gray-400'}>{i + 1}. {doc}</code>) : '空召回'}
              </div>
            })}
          </details>
        ))}
        {shown.length > limit && <button onClick={() => setLimit(limit + 20)} className={control}>再显示 20 题</button>}
      </div>
    </div>
  )
}

export default function RetrievalEvaluation() {
  const [k, setK] = useState(5)
  const [report, setReport] = useState<Report>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function run(file?: File) {
    setBusy(true)
    setError('')
    setReport(undefined)
    try {
      if (file && file.size > 25 * 1024 * 1024) throw new Error()
      const value = file ? JSON.parse(await file.text()) : await runRetrievalDemo(k)
      setReport(parseReport(value))
    } catch {
      setError(file ? '请导入不超过 25 MB 的检索评测 JSON 报告。' : '离线评测失败，请检查后台服务与管理员权限。')
    } finally {
      setBusy(false)
    }
  }
  return (
    <details className="rounded-lg bg-dark-700 p-5 mb-6">
      <summary className="cursor-pointer font-semibold text-gray-100">检索评测
        <span className="ml-3 text-xs font-normal text-gray-400">BM25 · 向量 · 混合召回 · 精排</span>
      </summary>
      <div className="mt-4 flex flex-wrap gap-3 items-center text-sm text-gray-300">
        <label>Top K　<select value={k} onChange={e => setK(Number(e.target.value))} disabled={busy} className={control}>
          {[1, 3, 5, 10, 20].map(v => <option key={v}>{v}</option>)}
        </select></label>
        <button className="rounded-lg px-4 py-2 bg-sky-700 hover:bg-sky-600 text-white disabled:opacity-50"
          disabled={busy} onClick={() => run()}>{busy ? '处理中…' : '运行离线实验'}</button>
        <label className={control + ' cursor-pointer focus-within:ring-2'}>
          导入本地报告
          <input type="file" accept=".json" className="sr-only" disabled={busy}
            onChange={e => { const file = e.target.files?.[0]; e.target.value = ''; if (file) run(file) }} />
        </label>
      </div>
      <p className="text-xs text-gray-400 mt-3">离线实验使用 30 道合成题和 32 条示例知识，不调用外部模型。业务报告由 evaluate_retrieval.py 生成，导入时只在浏览器中读取。</p>
      {error && <p role="alert" className="text-amber-300 mt-3">{error}</p>}
      {report && <Results data={report} key={report.dataset_sha256 + report.k} />}
    </details>
  )
}
