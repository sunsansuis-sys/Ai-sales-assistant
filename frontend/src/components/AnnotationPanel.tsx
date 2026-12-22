import { useEffect, useRef, useState } from 'react'
import { annotateStaging, getAnnotationQueue, type AnnotationQueue, type AnnotationTier, type AdminStats } from '../api'

export const tierNames: Record<AnnotationTier, string> = {
  unscored: '未精评', high: '高质量候选', review: '需复核', exclude: '建议排除', failed: '评审失败',
}
const errors: Record<string, string> = {
  invalid_turns: '缺少有效的角色或发言，请检查对话结构',
  invalid_length: '内容为空或超过 6,000 字，请先检查分段',
  temporary: '模型超时或限流，可稍后重试',
  provider: '模型服务异常，请检查密钥、模型名称和服务地址',
  invalid_response: '模型返回的评分不符合要求',
}
const risks: Record<string, string> = {
  privacy: '隐私残留', misleading: '可能误导', unsupported: '承诺缺乏依据',
  incomplete: '问答不完整', unsafe: '内容风险',
}
const dimensions = {
  completeness: '完整性', relevance: '相关性', accuracy: '回答准确性',
  usefulness: '实用性', role_clarity: '角色清晰度', naturalness: '自然度',
}
const button = 'px-3 py-2 rounded-lg text-sm bg-dark-500 hover:bg-dark-400 disabled:opacity-50 disabled:cursor-not-allowed'

interface Props {
  stats: AdminStats | null
  selected: Set<number>
  disabled: boolean
  running: boolean
  setRunning: (running: boolean) => void
  refresh: () => Promise<void>
}

export default function AnnotationPanel({ stats, selected, disabled, running, setRunning, refresh }: Props) {
  const [queue, setQueue] = useState<AnnotationQueue | null>(null)
  const [limit, setLimit] = useState(10)
  const [error, setError] = useState('')
  const [report, setReport] = useState('')
  const stop = useRef(false)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false; stop.current = true }
  }, [])

  useEffect(() => {
    let active = true
    setQueue(null)
    getAnnotationQueue(limit).then(data => {
      if (active) setQueue(data)
    }).catch(() => {
      if (active) setError('评审队列加载失败，请检查服务和管理员权限。')
    })
    return () => { active = false }
  }, [stats, limit])

  const run = async (ids: number[]) => {
    if (!queue?.configured || running || !ids.length) return
    stop.current = false
    setRunning(true)
    setError('')
    setReport('正在请求首条评审…')
    const count = { scored: 0, cached: 0, failed: 0, skipped: 0 }
    let input = 0, output = 0, cost = 0, attempts = 0, consecutiveFailures = 0
    let priced = true, incomplete = false
    try {
      for (const [index, id] of ids.entries()) {
        if (stop.current) break
        const result = await annotateStaging(id)
        if (!mounted.current) return
        count[result.state]++
        const usage = result.usage
        input += usage.prompt_tokens
        output += usage.completion_tokens
        attempts += usage.attempts
        incomplete ||= usage.incomplete
        if (usage.estimated_cost == null) priced = false
        else cost += usage.estimated_cost
        setReport([
          (index + 1) + '/' + ids.length + ' 条', '新评 ' + count.scored, '复用 ' + count.cached,
          '失败 ' + count.failed, '跳过 ' + count.skipped, '请求 ' + attempts + ' 次',
          '输入 ' + input + ' / 输出 ' + output + ' Token',
          incomplete ? '用量不完整' : priced ? '估算 ¥' + cost.toFixed(6) : '未配置单价',
        ].join('　'))
        consecutiveFailures = result.state === 'failed' ? consecutiveFailures + 1 : 0
        if (result.error === 'provider' || consecutiveFailures >= 3) {
          setError('批次已暂停。' + (errors[result.error || ''] || '请检查失败样本。'))
          break
        }
      }
    } catch (e: any) {
      const detail = e.response?.data?.detail
      setError(typeof detail === 'string' ? detail : '本批中止，已完成的评审已保存。请刷新后核对结果。')
    } finally {
      if (mounted.current) {
        await refresh()
        setRunning(false)
      }
    }
  }

  const blocked = disabled || running || !queue?.configured
  return (
    <section className="bg-dark-700 p-5 rounded-lg mb-6 text-gray-200">
      <div className="flex flex-wrap justify-between items-center gap-3">
        <h3 className="text-lg font-semibold">模型标注与质量评估</h3>
        {queue && <span className="text-xs text-gray-400">{queue.model || '仅本地初筛'} · {queue.version}</span>}
      </div>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 my-4">
        {(Object.keys(tierNames) as AnnotationTier[]).map(tier => (
          <div key={tier} className="bg-dark-600 px-4 py-3 rounded-lg">
            <p className="text-sm text-gray-400">{tierNames[tier]}</p>
            <p className="text-xl font-semibold mt-1">{queue ? queue.counts[tier] || 0 : '…'}</p>
          </div>
        ))}
      </div>
      <p className="text-xs text-gray-400 mb-3">
        统计范围为未人工修改的待审对话。启动后将脱敏发言发送给配置的模型，可能产生费用。评分仅供参考，仍需人工审核。
      </p>
      {queue && !queue.configured && <p className="mb-3 text-sm text-amber-300">配置 DEEPSEEK_API_KEY 或 OPENAI_API_KEY 并重启后端即可精评。</p>}
      <div className="flex flex-wrap items-center gap-3">
        <select aria-label="每批评审条数" disabled={running} value={limit} onChange={e => setLimit(Number(e.target.value))} className={button}>
          {[1, 5, 10, 20, 50, 100].map(n => <option key={n} value={n}>每批 {n} 条</option>)}
        </select>
        <button className={button + ' !bg-accent-primary text-white'} disabled={blocked || !queue?.ids.length}
          onClick={() => run(queue?.ids || [])}>精评下一批</button>
        <button className={button} disabled={blocked || !selected.size}
          onClick={() => run([...selected])}>评审所选（{selected.size}）</button>
        <button className={button} disabled={blocked || !queue?.retry_ids.length}
          onClick={() => run(queue?.retry_ids || [])}>重试失败项</button>
        {running && <button className={button} onClick={() => { stop.current = true }}>当前条结束后停止</button>}
      </div>
      <p aria-live="polite" className="text-sm text-sky-300 mt-3">{report}</p>
      {error && <p className="text-sm text-red-300 mt-2" role="alert">{error}</p>}
    </section>
  )
}

export function AssessmentDetail({ flags }: { flags?: Record<string, any> }) {
  const a = flags?.assessment
  if (!a) return null
  if (a.tier === 'failed') return (
    <p className="text-amber-300 text-sm mb-3">精评失败 · {errors[a.error] || '请稍后重试'}</p>
  )
  return (
    <div className="mb-4 rounded-lg bg-dark-600 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <strong className={a.tier === 'high' ? 'text-emerald-300' : 'text-amber-300'}>{tierNames[a.tier as AnnotationTier]}</strong>
        <span className="text-gray-100">{a.intent}</span>
        <span className="text-gray-400">分类置信度 {Math.round(a.confidence * 100)}%</span>
        {a.risks.map((risk: string) => <span key={risk} className="text-red-300">{risks[risk]}</span>)}
      </div>
      <p className="mt-2 text-gray-300">{a.reason}</p>
      <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-6 gap-3 my-3">
        {Object.entries(dimensions).map(([key, name]) => (
          <div key={key}>
            <div className="flex justify-between text-xs text-gray-300"><span>{name}</span><span>{a[key]}</span></div>
            <div className="mt-1.5 rounded-full bg-dark-800 h-1"><div className="bg-sky-400 h-1 rounded-full" style={{ width: a[key] * 10 + '%' }} /></div>
          </div>
        ))}
      </div>
      <p className="text-xs text-gray-400">{a.model} · {a.prompt_version} · {a.cached ? '复用已验证结果' : a.usage.prompt_tokens + ' 输入 / ' + a.usage.completion_tokens + ' 输出 Token'}</p>
    </div>
  )
}
