import { useCallback, useEffect, useState } from 'react'
import { Plug, RefreshCw, Upload, MessageSquare, Package, ShoppingCart, ExternalLink } from 'lucide-react'
import { cn } from '../utils'
import { useToast } from '../contexts/ToastContext'
import {
  getConnectors, getConnectorJobs, connectorSyncProducts, connectorSyncOrders,
  connectorPublish, connectorFetchChats,
  type ConnectorInfo, type ConnectorJob,
} from '../api'

const inputCls =
  'bg-dark-700 border border-dark-600 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-accent-primary/60'
const btnPrimary =
  'px-3 py-1.5 bg-accent-primary text-dark-950 rounded-lg text-sm font-medium hover:bg-accent-primary/90 transition-colors flex items-center gap-1.5 disabled:opacity-50'
const btnGhost =
  'px-3 py-1.5 bg-dark-700 text-gray-300 rounded-lg text-sm hover:bg-dark-600 transition-colors flex items-center gap-1.5 disabled:opacity-50'

const errMsg = (e: any) =>
  e?.response?.data?.detail || e?.response?.data?.message || e?.message || '请求失败'

const ACTION_LABELS: Record<string, string> = {
  sync_products: '同步商品',
  sync_orders: '同步订单',
  publish_video: '发布视频',
  fetch_chats: '拉取聊天',
}

export default function ConnectorsView() {
  const { showToast } = useToast()
  const [items, setItems] = useState<ConnectorInfo[]>([])
  const [note, setNote] = useState('')
  const [jobs, setJobs] = useState<ConnectorJob[]>([])
  const [loading, setLoading] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [c, j] = await Promise.all([getConnectors(), getConnectorJobs({ page_size: 30 })])
      setItems(c.items)
      setNote(c.note)
      setJobs(j.items)
    } catch (e: any) {
      showToast(errMsg(e), 'error')
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const run = async (fn: () => Promise<any>, okMsg: string) => {
    try {
      const res = await fn()
      showToast(res?.message || okMsg, 'success')
      load()
    } catch (e: any) {
      showToast(errMsg(e), 'error')
      load()
    }
  }

  return (
    <div className="flex-1 flex flex-col h-full overflow-hidden bg-dark-950">
      <header className="h-16 px-6 flex items-center justify-between border-b border-dark-600 bg-dark-800/80 backdrop-blur-sm flex-shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-full bg-gradient-to-br from-purple-500 to-fuchsia-600 flex items-center justify-center">
            <Plug size={20} className="text-white" />
          </div>
          <div>
            <h2 className="font-medium text-white">渠道接入</h2>
            <p className="text-xs text-gray-500">店铺 / 抖音发布 / WhatsApp —— 当前 Mock 模拟，配置密钥后自动切 Live</p>
          </div>
        </div>
        <button onClick={load} disabled={loading} className={btnGhost}>
          <RefreshCw size={14} className={loading ? 'animate-spin' : ''} /> 刷新
        </button>
      </header>

      <div className="flex-1 overflow-y-auto px-6 py-4 space-y-6">
        {note && (
          <p className="text-xs text-gray-500 bg-dark-800/60 border border-dark-700 rounded-lg px-3 py-2">{note}</p>
        )}

        {/* 连接器卡片 */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {items.map((c) => (
            <ConnectorCard key={c.key} connector={c} run={run} onError={(m) => showToast(m, 'error')} />
          ))}
        </div>

        {/* 任务记录 */}
        <div>
          <h3 className="text-white font-medium mb-2">同步任务记录</h3>
          <div className="bg-dark-800 border border-dark-600 rounded-xl overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-gray-500 border-b border-dark-700">
                  <th className="px-3 py-2 font-medium">时间</th>
                  <th className="px-3 py-2 font-medium">连接器</th>
                  <th className="px-3 py-2 font-medium">动作</th>
                  <th className="px-3 py-2 font-medium">模式</th>
                  <th className="px-3 py-2 font-medium">状态</th>
                  <th className="px-3 py-2 font-medium text-right">处理条数</th>
                  <th className="px-3 py-2 font-medium">信息</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((j) => (
                  <tr key={j.id} className="border-b border-dark-700/50">
                    <td className="px-3 py-2 text-xs text-gray-500">{j.started_at ? j.started_at.replace('T', ' ').slice(0, 19) : '-'}</td>
                    <td className="px-3 py-2 text-gray-300">{j.connector_key}</td>
                    <td className="px-3 py-2 text-gray-400">{ACTION_LABELS[j.action] || j.action}</td>
                    <td className="px-3 py-2">
                      <span className={cn('px-2 py-0.5 text-xs rounded-full', j.mode === 'live' ? 'bg-green-500/10 text-green-400' : 'bg-blue-500/10 text-blue-400')}>{j.mode}</span>
                    </td>
                    <td className="px-3 py-2">
                      <span className={cn('px-2 py-0.5 text-xs rounded-full', j.status === 'success' ? 'bg-green-500/10 text-green-400' : j.status === 'failed' ? 'bg-red-500/10 text-red-400' : 'bg-yellow-500/10 text-yellow-400')}>{j.status}</span>
                    </td>
                    <td className="px-3 py-2 text-right text-gray-300">{j.items_processed}</td>
                    <td className="px-3 py-2 text-xs text-gray-500 max-w-[280px] truncate" title={j.message || ''}>{j.message || '-'}</td>
                  </tr>
                ))}
                {jobs.length === 0 && (
                  <tr><td colSpan={7} className="px-3 py-8 text-center text-gray-500">还没有执行过任何同步</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  )
}

function ConnectorCard({ connector: c, run, onError }: {
  connector: ConnectorInfo
  run: (fn: () => Promise<any>, ok: string) => Promise<void>
  onError: (m: string) => void
}) {
  const [publishTitle, setPublishTitle] = useState('')
  const [publishTopic, setPublishTopic] = useState('')
  const [sinceDays, setSinceDays] = useState(7)

  return (
    <div className="bg-dark-800 border border-dark-600 rounded-xl p-4">
      <div className="flex items-start justify-between mb-2">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-lg bg-dark-700 flex items-center justify-center">
            {c.kind === 'publish' ? <Upload size={16} className="text-accent-primary" /> :
              c.kind === 'chat' ? <MessageSquare size={16} className="text-accent-primary" /> :
                <Package size={16} className="text-accent-primary" />}
          </div>
          <div>
            <p className="text-white font-medium">{c.name}</p>
            <p className="text-xs text-gray-500">{c.key} · {c.kind}</p>
          </div>
        </div>
        <div className="flex flex-col items-end gap-1">
          <span className={cn(
            'px-2 py-0.5 text-xs rounded-full font-medium',
            c.mode === 'live' ? 'bg-green-500/10 text-green-400' : 'bg-blue-500/10 text-blue-400'
          )}>
            {c.mode === 'live' ? 'Live 真实模式' : 'Mock 模拟'}
          </span>
          <span className={cn('text-[11px]', c.configured ? 'text-green-400' : 'text-gray-500')}>
            {c.configured ? '密钥已配置' : '未配置密钥'}
          </span>
        </div>
      </div>

      <div className="flex flex-wrap gap-1 mb-3">
        {(c.capabilities || []).map((cap) => (
          <span key={cap} className="px-1.5 py-0.5 text-[10px] rounded bg-dark-600 text-gray-400">{cap}</span>
        ))}
      </div>

      {!c.configured && c.config_env.length > 0 && (
        <p className="text-[11px] text-gray-500 mb-3">
          在 backend/.env 配置 <code className="text-gray-400">{c.config_env.join(', ')}</code> 后切为 live
        </p>
      )}

      {c.api_docs && (
        <a href={c.api_docs} target="_blank" rel="noreferrer" className="text-[11px] text-accent-primary hover:underline inline-flex items-center gap-1 mb-3">
          <ExternalLink size={11} /> 官方 API 文档
        </a>
      )}

      {c.last_job && (
        <p className="text-[11px] text-gray-500 mb-3">
          上次任务：{ACTION_LABELS[c.last_job.action] || c.last_job.action} · {c.last_job.status}
          {c.last_job.started_at ? ` · ${c.last_job.started_at.replace('T', ' ').slice(0, 16)}` : ''}
          {c.job_count ? `（共 ${c.job_count} 次）` : ''}
        </p>
      )}

      {/* 动作区 */}
      {c.kind === 'shop' && (
        <div className="flex gap-2 flex-wrap">
          <button className={cn(btnGhost, 'text-xs')} onClick={() => run(() => connectorSyncProducts(c.key), '商品同步完成')}>
            <Package size={13} /> 同步商品
          </button>
          <button className={cn(btnGhost, 'text-xs')} onClick={() => run(() => connectorSyncOrders(c.key), '订单同步完成')}>
            <ShoppingCart size={13} /> 同步订单
          </button>
        </div>
      )}

      {c.kind === 'publish' && (
        <div className="space-y-2">
          <div className="flex gap-2">
            <input placeholder="视频标题" className={cn(inputCls, 'flex-1 text-xs')} value={publishTitle} onChange={(e) => setPublishTitle(e.target.value)} />
            <input placeholder="#话题" className={cn(inputCls, 'w-32 text-xs')} value={publishTopic} onChange={(e) => setPublishTopic(e.target.value)} />
          </div>
          <button
            className={btnPrimary}
            onClick={() => {
              if (!publishTitle) { onError('请填写视频标题'); return }
              run(async () => {
                const res = await connectorPublish(c.key, publishTitle, publishTopic)
                setPublishTitle(''); setPublishTopic('')
                return res
              }, '发布任务已提交')
            }}
          >
            <Upload size={13} /> 发布视频
          </button>
        </div>
      )}

      {c.kind === 'chat' && (
        <div className="flex items-center gap-2">
          <label className="text-xs text-gray-500">拉取最近</label>
          <input type="number" min={1} max={90} className={cn(inputCls, 'w-20 text-xs')} value={sinceDays}
            onChange={(e) => setSinceDays(Number(e.target.value))} />
          <label className="text-xs text-gray-500">天</label>
          <button className={cn(btnGhost, 'text-xs')} onClick={() => run(() => connectorFetchChats(c.key, sinceDays), '聊天记录拉取完成')}>
            <MessageSquare size={13} /> 拉取聊天记录
          </button>
        </div>
      )}
    </div>
  )
}
