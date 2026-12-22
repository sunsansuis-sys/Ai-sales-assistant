import { useEffect, useState } from 'react'
import { ArrowRight, RefreshCw } from 'lucide-react'
import api, { type AdminStats } from '../api'
import {
  difference, issueNames, issueScope, rateNames,
  type Cohort, type Issue, type QualityFilter, type QualityReport,
} from '../dataQuality'

const outcomes: Record<string, string> = {
  kept: '保留', duplicate: '合并重发', existing: '已有来源', rejected: '原记录已拒绝',
  chitchat: '闲聊', sensitive: '敏感内容', spam: '广告', system: '系统消息', media: '媒体',
  short: '过短', other: '其他',
}

interface Trial {
  rule_version: string; window_seconds: number; total: number; filtered: number; masked: number
  blocks: number; paired: number; outcomes: Record<string, number>
}

function RulePreview({ cohort }: { cohort: Cohort }) {
  const [minutes, setMinutes] = useState(5)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [trials, setTrials] = useState<Trial[]>([])
  async function run() {
    setBusy(true)
    setError('')
    try {
      const { data } = await api.get<Trial>('/admin/quality/replay', { params: {
        from_ts: cohort.from_ts, before_ts: cohort.before_ts, window_seconds: minutes * 60,
      } })
      setTrials(prev => [...prev.filter(t => t.window_seconds !== data.window_seconds), data]
        .sort((a,b) => a.window_seconds - b.window_seconds))
    } catch (e: unknown) {
      const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
      setError(typeof detail === 'string' ? detail : '试算未完成，请缩短日期范围或检查服务。')
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className="mt-4 p-4 rounded-lg bg-dark-800">
      <div className="flex gap-3 items-center flex-wrap">
        <h3 className="font-semibold text-white">当前规则试算</h3>
        <select aria-label="试算分段间隔" className="rounded px-2 py-1 bg-dark-600" disabled={busy}
          value={minutes} onChange={e => setMinutes(Number(e.target.value))}>
          {[1, 3, 5, 10, 15, 30, 60].map(n => <option key={n} value={n}>{n} 分钟</option>)}
        </select>
        <button onClick={run} disabled={busy || !cohort.messages.total || cohort.messages.total > 10000}
          className="rounded px-3 py-1.5 bg-sky-500/20 text-sky-200 disabled:opacity-50">
          {busy ? '试算中…' : '只读试算'}
        </button>
      </div>
      <p className="text-xs text-gray-400 mt-2">仅用所选日期内的消息重新分段，不接续历史对话，不写入数据库。切换间隔可对比结果。双向指客户和客服均有发言。</p>
      {cohort.messages.total > 10000 && <p className="text-xs text-amber-300 mt-2">范围超过 10,000 条消息，请缩短日期范围。</p>}
      {error && <p role="alert" className="text-amber-300 mt-2">{error}</p>}
      {trials.length > 0 && <div className="overflow-x-auto mt-3">
        <table className="w-full whitespace-nowrap text-right text-xs tabular-nums">
          <thead className="text-gray-400"><tr>
            {['规则', '间隔', '消息', '保留', '重发', '规则过滤', '原已拒绝', '脱敏', '对话段', '双向段'].map(t => <th className="px-2 py-2" key={t}>{t}</th>)}
          </tr></thead>
          <tbody>{trials.map(t => <tr key={t.window_seconds} className="border-t border-dark-500">
            {[t.rule_version, t.window_seconds / 60 + ' 分钟', t.total, t.outcomes.kept || 0, t.outcomes.duplicate || 0,
              t.filtered, t.outcomes.rejected || 0, t.masked, t.blocks, t.paired].map((v,i) => <td className="p-2" key={i}>{v}</td>)}
          </tr>)}</tbody>
        </table>
      </div>}
    </section>
  )
}

interface Props {
  stats: AdminStats | null
  disabled: boolean
  onInspect: (filter: QualityFilter, label: string) => void
}

export default function DataQualityPanel({ stats, disabled, onInspect }: Props) {
  const [open, setOpen] = useState(false)
  const [days, setDays] = useState(7)
  const [end, setEnd] = useState('')
  const [revision, setRevision] = useState(0)
  const [report, setReport] = useState<QualityReport>()
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    if (!open) return
    const controller = new AbortController()
    setFailed(false)
    setReport(undefined)
    api.get<QualityReport>('/admin/quality', {
      params: { days, end: end || undefined }, signal: controller.signal,
    }).then(({ data }) => {
      if (!controller.signal.aborted) setReport(data)
    }).catch(() => { if (!controller.signal.aborted) setFailed(true) })
    return () => controller.abort()
  }, [open, days, end, revision, stats])

  const curr = report?.current
  const prev = report?.previous
  const m = curr?.messages
  const s = curr?.stages
  const ratios = m && s ? {
    coverage: m.recorded + ' / ' + m.total + ' 条有决策',
    assessed: s.scored + ' / ' + s.total + ' 段精评成功',
    failure: s.failed_assessments + ' / ' + (s.scored + s.failed_assessments) + ' 段精评失败',
    approval: s.approved + ' / ' + (s.approved + s.rejected) + ' 段已完成审核',
  } : null

  return (
    <details className="bg-dark-700 text-gray-300 rounded-lg p-5 mb-6 text-sm" onToggle={e => setOpen(e.currentTarget.open)}>
      <summary className="cursor-pointer text-base font-semibold text-gray-100">
        数据质量监控 <span className="ml-2 text-xs font-normal text-gray-400">清洗记录 · 精评 · 人工审核</span>
      </summary>
      <div className="mt-4 flex items-center gap-3 flex-wrap">
        <div className="inline-flex gap-1 rounded-lg p-1 bg-dark-800">
          {[7, 30, 0].map(n => <button key={n} aria-pressed={days === n} onClick={() => setDays(n)}
            className={'rounded px-3 py-1.5 ' + (days === n ? 'bg-sky-500/20 text-sky-200' : 'hover:bg-dark-600')}>
            {n ? n + ' 天' : '全部'}</button>)}
        </div>
        <label className="flex items-center gap-2">截止日期
          <input type="date" min="2025-10-01" max="2099-12-31" value={end} onChange={e => setEnd(e.target.value)}
            className="bg-dark-800 px-2 py-1.5 rounded text-gray-200 [color-scheme:dark]" />
        </label>
        {end && <button className="text-sky-300" onClick={() => setEnd('')}>回到最新数据日</button>}
        <button className="ml-auto flex items-center gap-1 text-sky-300" onClick={() => setRevision(v => v + 1)}>
          <RefreshCw size={14} /> 刷新
        </button>
      </div>
      {failed ? <p role="alert" className="mt-3 text-amber-300">读取失败，请检查日期、管理员权限和数据库连接。</p>
        : !report ? <p role="status" className="mt-3">正在汇总…</p>
          : !curr || !m || !s || !ratios ? <p className="mt-3">暂无符合范围的私聊消息或暂存对话。</p> : <>
            <p className="mt-3 text-xs text-gray-400">
              {curr.start} 至 {curr.end} · 北京时间 · {end ? '指定截止日期' : '截至最新数据日'}
              {prev && ' · 对比 ' + prev.start + ' 至 ' + prev.end}
            </p>
            <p className="mt-1 text-xs text-gray-400">消息按发送日期、对话按首条消息日期分组。精评和审核采用当前状态。</p>
            <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
              {(Object.keys(rateNames) as (keyof typeof rateNames)[]).map(k => {
                const value = curr.rates[k]
                return <div key={k} className="bg-dark-800 rounded-lg p-4 tabular-nums">
                  <div>{rateNames[k]}</div>
                  <div className="mt-2 text-2xl text-white font-semibold">{value == null ? '—' : (value * 100).toFixed(1) + '%'}</div>
                  <div className="mt-1 text-xs text-gray-400">{k === 'coverage' && !m.available ? '历史决策表缺失' : ratios[k]}</div>
                  {report.days > 0 && <div className="mt-2 text-xs text-sky-200">{difference(value, prev?.rates[k])}</div>}
                </div>
              })}
            </div>
            <div className="mt-4 grid grid-cols-1 lg:grid-cols-2 gap-4">
              <section className="p-4 border border-dark-500 rounded-lg">
                <h3 className="font-semibold text-white">消息去向 <span className="text-xs text-gray-400 ml-2">{m.total.toLocaleString()} 条</span></h3>
                {m.recorded ? <>
                  <p className="mt-2 text-xs text-gray-400">规则过滤 {m.filtered} 条，脱敏标记 {m.masked} 条。脱敏可与任一去向重叠。</p>
                  {Object.entries(m.outcomes).filter(([, n]) => n > 0).sort((a,b) => b[1] - a[1]).map(([k,n]) => (
                    <div key={k} className="flex gap-3 items-center mt-3 text-xs">
                      <span className="w-24">{outcomes[k]}</span>
                      <div className="flex-1 h-2 rounded-full bg-dark-800 overflow-hidden">
                        <div className="bg-sky-400 h-full rounded-full" style={{ width: n * 100 / m.recorded + '%' }} />
                      </div>
                      <span className="w-16 text-right tabular-nums">{n.toLocaleString()}</span>
                    </div>
                  ))}
                </> : <p className="mt-3 text-gray-400">没有可统计的清洗决策。</p>}
                {m.missing > 0 && <p className="mt-3 text-xs text-amber-300">{m.missing.toLocaleString()} 条缺少决策，可能含升级前记录，不能据此判断是否被过滤。</p>}
              </section>
              <section className="p-4 border border-dark-500 rounded-lg">
                <h3 className="font-semibold text-white">审核排查 <span className="text-xs text-gray-400 ml-2">{s.total} 段对话 · 待审 {s.pending}</span></h3>
                <p className="my-2 text-xs text-gray-400">同一段可符合多项。点击数量进入对应暂存列表。</p>
                {(Object.keys(issueNames) as Issue[]).map(k => (
                  <button key={k} disabled={disabled || !s.issues[k]} onClick={() => onInspect(issueScope(curr, k), curr.start + ' 至 ' + curr.end)}
                    className="w-full py-2 flex justify-between gap-2 items-center text-left border-t border-dark-600 enabled:hover:text-sky-300 disabled:opacity-50">
                    {issueNames[k]}
                    <span className="inline-flex items-center gap-2 text-sky-200 tabular-nums">{s.issues[k]}<ArrowRight size={14} /></span>
                  </button>
                ))}
                {s.unknown_tier > 0 && <p className="mt-2 text-amber-300 text-xs">另有 {s.unknown_tier} 段分级无法识别。</p>}
              </section>
            </div>
            <RulePreview cohort={curr} />
          </>}
    </details>
  )
}
