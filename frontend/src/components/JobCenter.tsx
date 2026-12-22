import { useCallback, useEffect, useRef, useState } from 'react'
import { changeJob, listJobs, submitJob, type Job, type JobAction, type JobRequest } from '../jobs'

const labels = { clean: '全量清洗', annotate: '模型精评', knowledge: '重建标注知识库' }
const states = { queued: '排队中', running: '处理中', paused: '已暂停', completed: '已完成', cancelled: '已取消', failed: '需处理' }
const errors: Record<string, string> = {
  batch_failed: '当前批次已回滚，请检查服务后继续。',
  missing_model: '标注模型未配置。',
  config_changed: '模型配置已变化，请恢复原配置后继续，或取消后新建。',
  model_failures: '模型调用失败或连续三条异常。继续时跳过已尝试项，失败样本可在标注区单独重试。',
  no_knowledge: '没有可发布的有效对话，已保留原知识库。请取消并在审核后重新提交。',
  sources_changed: '构建期间审核内容已变化，原知识库保持不变。请取消并重新提交。',
  draft_missing: '暂存数据不完整，请取消并重新提交。',
  invalid_embedding: '向量条数、数值或维度不正确。',
  retrying: '暂时不可用，等待自动重试。',
  worker_lost: '执行进程中断，请检查服务。',
}
const button = 'rounded-lg px-3 py-2 bg-dark-500 text-gray-100 hover:bg-dark-400 disabled:opacity-40 disabled:cursor-not-allowed'
const active = (job: Job) => job.state === 'running' || job.state === 'queued'
const open = (job: Job) => job.state !== 'completed' && job.state !== 'cancelled'

function details(job: Job) {
  const m = job.metrics
  if (job.kind === 'clean') return [
    (job.options.window_seconds || 0) / 60 + ' 分钟窗口', '新增 ' + (m.created || 0) + ' 段',
    '脱敏 ' + (m.masked || 0), '去重 ' + (m.duplicate || 0),
  ]
  if (job.kind === 'knowledge') return [
    job.lexical_only ? '仅关键词' : '向量 + 关键词', '已准备 ' + (m.prepared || 0),
    '跳过 ' + (m.skipped || 0), '已发布 ' + (m.published || 0),
  ]
  return ['已评分 ' + (m.scored || 0), '缓存 ' + (m.cached || 0), '跳过 ' + (m.skipped || 0),
    '失败 ' + (m.failed || 0), ((m.prompt_tokens || 0) + (m.completion_tokens || 0)) + ' tokens',
    m.unknown_cost ? '费用未知' : '预计 ¥' + (m.estimated_cost || 0).toFixed(4)]
}

export default function JobCenter({ windowMinutes, disabled, onChange, refresh }: {
  windowMinutes: number, disabled: boolean, onChange: (busy: boolean) => void, refresh: () => void
}) {
  const [jobs, setJobs] = useState<Job[]>([])
  const [pending, setPending] = useState(false)
  const [more, setMore] = useState(false)
  const [error, setError] = useState('')
  const [limit, setLimit] = useState(50)
  const previous = useRef<Job[]>([])
  const version = useRef(0)
  const refreshRef = useRef(refresh)
  refreshRef.current = refresh

  const update = useCallback((rows: Job[]) => {
    if (previous.current.some(old => active(old) && !rows.some(r => r.id === old.id && active(r)))) {
      refreshRef.current()
    }
    previous.current = rows
    setJobs(rows)
    onChange(rows.some(j => active(j) && j.kind !== 'knowledge'))
  }, [onChange])

  const load = useCallback(async () => {
    const rev = ++version.current
    try {
      const rows = await listJobs()
      if (rev === version.current) {
        update(rows)
        setError('')
      }
    } catch {
      if (rev === version.current) setError('任务状态暂时不可用，请刷新。')
    }
  }, [update])

  useEffect(() => {
    load()
    const timer = setInterval(() => {
      if (!document.hidden && previous.current.some(active)) load()
    }, 2500)
    const visible = () => { if (!document.hidden) load() }
    document.addEventListener('visibilitychange', visible)
    return () => { version.current++; clearInterval(timer); document.removeEventListener('visibilitychange', visible) }
  }, [load])

  const run = async (send: () => Promise<Job>) => {
    setPending(true)
    setError('')
    try {
      const row = await send()
      version.current++
      update([row, ...previous.current.filter(j => j.id !== row.id)])
      await load()
    } catch (e: any) {
      const detail = e.response?.data?.detail
      setError(typeof detail === 'string' ? detail : '无法提交操作，请刷新任务状态后重试。')
    } finally {
      setPending(false)
    }
  }

  function start(options: JobRequest) {
    if (options.kind === 'annotate' && !window.confirm('将最多 ' + limit + ' 条未精评对话脱敏后发送给标注模型，可能产生费用。继续吗？')) return
    if (options.kind === 'knowledge' && !window.confirm('将从审核通过的对话重建标注知识库。已配置向量服务时将发送脱敏内容，可能产生费用。成功后替换旧标注分块，继续吗？')) return
    run(() => submitJob(options))
  }

  function action(row: Job, op: JobAction) {
    if (op === 'cancel' && !window.confirm('当前批次完成后取消。已提交的清洗和评分会保留，未发布的知识草稿会清除。继续吗？')) return
    run(() => changeJob(row.id, op))
  }

  const blocked = (kind: Job['kind']) => disabled || pending || jobs.some(j => open(j) && j.kind === kind)
  const rows = more ? jobs : jobs.filter((j, i) => open(j) || i < 3)
  return (
    <section className="rounded-lg bg-dark-700 p-5 mb-6 text-sm text-gray-300">
      <div className="flex flex-wrap justify-between items-center gap-3">
        <h3 className="font-semibold text-lg text-white">后台任务</h3>
        <button className="text-sky-300" onClick={load}>刷新状态</button>
      </div>
      <p className="text-xs text-gray-400 mt-2">关闭页面后继续执行。暂停或取消在当前批次结束后生效。失败或暂停的任务会保留进度，取消后可重新提交。</p>
      <div className="flex flex-wrap gap-3 mt-4 items-center">
        <button className={button + ' !bg-accent-primary'} disabled={blocked('clean')}
          onClick={() => start({ kind: 'clean', window_seconds: windowMinutes * 60, batch_size: 500 })}>一键处理全部 · {windowMinutes} 分钟窗口</button>
        <div className="flex items-center gap-2">
          <select className={button} aria-label="后台精评上限" value={limit} onChange={e => setLimit(Number(e.target.value))}>
            {[10, 50, 100, 500, 1000, 5000, 10000].map(n => <option key={n} value={n}>最多 {n} 条</option>)}
          </select>
          <button className={button} disabled={blocked('annotate')} onClick={() => start({ kind: 'annotate', limit })}>后台精评</button>
        </div>
        <button className={button} disabled={blocked('knowledge')} onClick={() => start({ kind: 'knowledge' })}>重建标注知识库</button>
      </div>
      {error && <p role="alert" className="text-amber-300 mt-3">{error}</p>}
      {rows.map(job => (
        <div key={job.id} className="mt-4 border-t border-dark-500 pt-3">
          <div className="flex items-center gap-3 flex-wrap">
            <strong className="text-white">#{job.id} {labels[job.kind]}</strong>
            <span className={job.state === 'completed' ? 'text-emerald-300' : 'text-sky-300'}>
              {job.requested ? (job.requested === 'paused' ? '等待暂停' : '等待取消') : states[job.state]}
            </span>
            <span className="tabular-nums">{job.processed} / {job.total ?? '…'} 条{job.retries ? ' · 重试 ' + job.retries : ''}</span>
            <span className="text-xs text-gray-400">{new Date(job.created_at * 1000).toLocaleString()}</span>
            {open(job) && <div className="ml-auto flex gap-3">
              {!job.requested && <button className="text-sky-300" disabled={pending || (!active(job) && disabled)}
                onClick={() => action(job, active(job) ? 'pause' : 'resume')}>{active(job) ? '暂停' : '继续'}</button>}
              <button className="text-red-300" disabled={pending || job.requested === 'cancelled'} onClick={() => action(job, 'cancel')}>取消</button>
            </div>}
          </div>
          {open(job) && <progress className="w-full h-1.5 accent-sky-400" max={job.total || 1}
            value={job.total == null ? undefined : job.processed} aria-label={labels[job.kind] + '进度'} />}
          <p className="mt-1 text-xs text-gray-400">{details(job).join('　·　')}</p>
          {job.error && <p className="text-amber-300 mt-1">{errors[job.error] || job.error}</p>}
        </div>
      ))}
      {jobs.length > 3 && <button className="mt-4 text-sky-300" onClick={() => setMore(!more)}>{more ? '收起历史' : '查看近期任务'}</button>}
    </section>
  )
}
