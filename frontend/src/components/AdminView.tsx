import { Link, useSearchParams } from 'react-router-dom'
import { Database, Tags, Library, Cpu, ShieldCheck, ArrowRight, SlidersHorizontal } from 'lucide-react'
import StandardsPanel from './StandardsPanel'
import './admin.css'
import ReleasePanel from './ReleasePanel'
import SecurityPanel from './SecurityPanel'
import ObservabilityPanel from './ObservabilityPanel'
import MediaPanel from './MediaPanel'
import { useState, useEffect, useCallback, useRef } from 'react'
import { X, Loader2, RefreshCw, CheckCircle2, XCircle, Trash2, Settings, Eye, EyeOff, ChevronLeft, ChevronRight } from 'lucide-react'
import { cn, formatDateTime } from '../utils'
import { useToast } from '../contexts/ToastContext'
import { useAuth } from '../contexts/AuthContext'
import AnnotationPanel, { AssessmentDetail, tierNames } from './AnnotationPanel'
import ConfirmDialog from './ConfirmDialog'
import JobCenter from './JobCenter'
import DataQualityPanel from './DataQualityPanel'
import { issueNames, type QualityFilter } from '../dataQuality'
import FineTunePanel from './FineTunePanel'
import RetrievalEvaluation from './RetrievalEvaluation'
import {
  getAdminStats,
  preprocessSessions,
  getStagingConversations,
  getStagingDetail,
  approveStaging,
  rejectStaging,
  batchActionStaging,
  cleanOldData,
  type StagingConversation,
  type CleaningMetrics,
  type AnnotationTier,
  type AdminStats
} from '../api'

const sections = [
  { id: 'data', label: '数据管理', icon: Database, title: '数据概览', description: '查看微信会话的处理进度，预览清洗效果后再批量处理。' },
  { id: 'review', label: '数据标注', icon: Tags, title: '对话审核', description: '根据模型评分筛选对话，核对原始消息并确认分类与训练授权。' },
  { id: 'knowledge', label: '知识库管理', icon: Library, title: '标准业务知识库', description: '维护客服统一答复，管理图片、语音资料并评估检索效果。' },
  { id: 'training', label: '模型训练', icon: Cpu, title: '训练数据与实验', description: '核对训练授权，导出样本并查看本地微调结果。' },
  { id: 'system', label: '系统管理', icon: ShieldCheck, title: '权限与运行监控', description: '管理账号权限，追踪 AI 调用异常与版本变更。' },
]

interface AdminViewProps {
  onClose: () => void
}

const CATEGORY_OPTIONS = [
  { id: 'product', name: '商品咨询', color: 'bg-blue-600' },
  { id: 'price', name: '价格与促销', color: 'bg-green-600' },
  { id: 'logistics', name: '下单与物流', color: 'bg-cyan-600' },
  { id: 'aftersale', name: '售后处理', color: 'bg-yellow-600' },
  { id: 'refund', name: '退款挽留', color: 'bg-red-600' },
  { id: 'crossborder', name: '跨境与关税', color: 'bg-indigo-600' },
  { id: 'review', name: '好评与晒单', color: 'bg-pink-600' },
  { id: 'repurchase', name: '复购激活', color: 'bg-purple-600' },
  { id: 'qa', name: '通用问答', color: 'bg-teal-600' },
  { id: 'knowledge', name: '商品知识', color: 'bg-orange-600' },
  { id: 'casual', name: '闲聊', color: 'bg-gray-600' },
  { id: 'junk', name: '垃圾数据', color: 'bg-gray-700' },
]

export default function AdminView({ onClose }: AdminViewProps) {
  const { showSuccess, showError } = useToast()
  const { user } = useAuth()
  const [params, setParams] = useSearchParams()
  const section = sections.find(item => item.id === params.get('tab')) || sections[0]
  const active = section.id
  const scrollArea = useRef<HTMLDivElement>(null)
  const [knowledgeOpened, setKnowledgeOpened] = useState(active === 'knowledge')
  useEffect(() => {
    if (active === 'knowledge') setKnowledgeOpened(true)
    if (scrollArea.current) scrollArea.current.scrollTop = 0
  }, [active])
  const switchTab = (tab: string) => setParams({ tab })

  const [annotating, setAnnotating] = useState(false)
  const [tier, setTier] = useState<AnnotationTier | ''>('')
  const [category, setCategory] = useState('')
  const [stats, setStats] = useState<AdminStats | null>(null)
  const [conversations, setConversations] = useState<StagingConversation[]>([])
  const [loading, setLoading] = useState(false)
  const [preprocessing, setPreprocessing] = useState(false)
  const [selectedStatus, setSelectedStatus] = useState<'pending' | 'approved' | 'rejected' | 'all'>('all')  // 默认显示全部
  const [selectedConversations, setSelectedConversations] = useState<Set<number>>(new Set())
  const [currentPage, setCurrentPage] = useState(1)
  const [totalPages, setTotalPages] = useState(1)  // 分页总数
  const [totalItems, setTotalItems] = useState(0)  // 总条目数
  const [selectedDetail, setSelectedDetail] = useState<number | null>(null)
  const [showOriginal, setShowOriginal] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [confirmDialog, setConfirmDialog] = useState<{
    isOpen: boolean
    title: string
    message: string
    onConfirm: () => void
  }>({
    isOpen: false,
    title: '',
    message: '',
    onConfirm: () => { },
  })

  const [quality, setQuality] = useState<{ filter: QualityFilter; label: string }>()

  const requestNumber = useRef(0)
  const [listFailed, setListFailed] = useState(false)
  const [backgroundBusy, setBackgroundBusy] = useState(false)

  const loadStats = useCallback(async () => {
    setError(null)
    try {
      const data = await getAdminStats()
      if (!data.sessions) {
        data.sessions = { total: 0, processed: 0, unprocessed: 0 }
      }
      setStats(data)
    } catch (error: any) {
      console.error('Failed to load admin stats:', error)
      const errorMsg = error.response?.data?.detail || error.message || '加载统计信息失败，请检查后端服务'
      setError(errorMsg)
      setStats({
        raw_chats: { total: 0, pending: 0, approved: 0, rejected: 0 },
        sessions: { total: 0, processed: 0, unprocessed: 0 },
        staging_conversations: { total: 0, pending: 0, approved: 0, rejected: 0 }
      })
    }
  }, [])

  const loadConversations = useCallback(async (page: number = 1) => {
    const request = ++requestNumber.current
    setLoading(true)
    setListFailed(false)
    try {
      const pageSize = 20
      const data = await getStagingConversations({
        ...quality?.filter,
        status: selectedStatus,
        tier: tier || undefined,
        category: category || undefined,
        page: page,
        page_size: pageSize,
      })
      if (request !== requestNumber.current) return
      setConversations(data.items)
      if (quality) {
        setSelectedConversations(new Set())
        setSelectedDetail(null)
      }
      setCurrentPage(page)
      setTotalItems(data.total)
      setTotalPages(Math.ceil(data.total / pageSize))
    } catch (error) {
      if (request !== requestNumber.current) return
      setConversations([])
      setTotalItems(0)
      setTotalPages(0)
      setListFailed(true)
      console.error('Failed to load conversations:', error)
    } finally {
      if (request === requestNumber.current) setLoading(false)
    }
  }, [selectedStatus, tier, category, quality])

  useEffect(() => {
    loadStats()
  }, [loadStats])

  useEffect(() => {
    if (active !== 'review') return
    setSelectedConversations(new Set())
    setConversations([])
    setSelectedDetail(null)
    setTotalItems(0)
    loadConversations(1)
  }, [loadConversations, active])

  const handleCleanOldData = async () => {
    if (!confirm('将清理所有2025年10月以前和群聊的暂存区数据。是否继续？')) {
      return
    }

    setPreprocessing(true)
    try {
      const result = await cleanOldData()
      showSuccess(result.message)
      await loadStats()
      await loadConversations(1)
    } catch (error: any) {
      console.error('Failed to clean old data:', error)
      showError('清理失败：' + (error.response?.data?.detail || error.message))
    } finally {
      setPreprocessing(false)
    }
  }

  const [windowMinutes, setWindowMinutes] = useState(5)
  const [report, setReport] = useState<CleaningMetrics | null>(null)

  const handlePreprocess = async (preview = false) => {
    setPreprocessing(true)
    setError(null)
    setReport(null)
    const summary: CleaningMetrics = { processed: 0, created: 0, preview: Number(preview), minutes: windowMinutes }
    try {
      const result = await preprocessSessions({ preview, window_seconds: windowMinutes * 60, limit: 50 })
      Object.assign(summary, result.metrics, { processed: result.processed, created: result.total_created })
      setReport(summary)
      if (result.failed) {
        if (preview) throw new Error('部分会话预览失败，请重试。')
        throw new Error('本批有 ' + result.failed + ' 个会话失败，已回滚。其余结果已保存，可重试。')
      }
      if (preview) {
        showSuccess('已预览下一批的清洗结果，数据未修改。')
        return
      }
      showSuccess(summary.processed
        ? '已处理 ' + summary.processed + ' 个会话，新增 ' + summary.created + ' 段对话'
        : '没有待清洗的新消息', 5000)
    } catch (error: any) {
      showError('清洗中止：' + (error.response?.data?.detail || error.message))
    } finally {
      if (!preview) {
        setSelectedConversations(new Set())
        setSelectedStatus('pending')
        await loadStats()
        if (selectedStatus === 'pending') await loadConversations(1)
      }
      setPreprocessing(false)
    }
  }

  const handleApprove = async (id: number, category?: string, trainingAllowed = false) => {
    try {
      await approveStaging(id, category, trainingAllowed)
      await loadStats()
      await loadConversations(1)
      showSuccess(trainingAllowed ? '已记录逐条训练授权，导出时还将检查来源与隐私' : '审核通过')
    } catch (error) {
      console.error('Failed to approve:', error)
      showError('审核失败')
    }
  }

  const handleReject = async (id: number) => {
    try {
      await rejectStaging(id)
      await loadStats()
      await loadConversations(1)
      showSuccess('已拒绝')
    } catch (error) {
      console.error('Failed to reject:', error)
      showError('拒绝失败')
    }
  }

  const handleBatchAction = async (action: 'approve' | 'reject' | 'delete', category?: string) => {
    if (selectedConversations.size === 0) return
    setLoading(true)
    try {
      await batchActionStaging({
        staging_ids: Array.from(selectedConversations),
        action,
        category,
      })
      setSelectedConversations(new Set())
      await loadStats()
      await loadConversations(1)
      showSuccess('批量操作成功')
    } catch (error) {
      console.error('Failed to perform batch action:', error)
      showError('批量操作失败')
    } finally {
      setLoading(false)
    }
  }

  const handleToggleSelect = (id: number) => {
    setSelectedConversations(prev => {
      const newSet = new Set(prev)
      if (newSet.has(id)) {
        newSet.delete(id)
      } else {
        newSet.add(id)
      }
      return newSet
    })
  }

  const handleViewDetail = async (id: number) => {
    if (selectedDetail === id) {
      setSelectedDetail(null)
      return
    }
    setSelectedDetail(id)
  }

  return (
    <div className="admin-shell h-full min-h-0 flex flex-col overflow-clip text-gray-200">
      <header className="shrink-0 bg-dark-800 border-b border-dark-600">
        <div className="max-w-7xl mx-auto px-4 sm:px-7">
          <div className="flex items-center justify-between py-3">
            <div className="flex gap-3 items-center">
              <span className="rounded-xl bg-indigo-500/15 text-indigo-300 p-2"><SlidersHorizontal size={19}/></span>
              <h1 className="font-semibold text-white">后台管理</h1>
            </div>
            <button aria-label="关闭后台管理" onClick={onClose} className="p-2 hover:bg-dark-600 rounded-lg text-gray-400"><X size={18}/></button>
          </div>
          <nav aria-label="后台模块" className="flex gap-2 sm:gap-5 overflow-x-auto">
            {sections.map(({id, label, icon: Icon}) => <button key={id} onClick={() => switchTab(id)}
              aria-current={active === id ? 'page' : undefined}
              className={cn('flex items-center shrink-0 gap-2 px-2 py-3 border-b-2 text-sm transition-colors',
                active === id ? 'border-indigo-400 text-indigo-300 font-semibold' : 'border-transparent text-gray-400 hover:text-white')}>
              <Icon size={16}/>{label}
              {id === 'review' && !!stats?.staging_conversations.pending &&
                <span className="bg-dark-600 rounded-full px-2 text-xs">{stats.staging_conversations.pending.toLocaleString()}</span>}
            </button>)}
          </nav>
        </div>
      </header>
      <div ref={scrollArea} className="flex-1 min-h-0 overflow-y-auto overscroll-contain">
        <div className="max-w-7xl mx-auto px-4 py-6 sm:px-7 sm:py-8">
          <div className="flex flex-wrap justify-between items-center gap-4 mb-6">
            <div><h2 className="text-2xl font-semibold tracking-tight text-white">{section.title}</h2>
              <p className="mt-1.5 text-sm text-gray-400">{section.description}</p></div>
            {active === 'data' && <button className="admin-link" onClick={() => {setSelectedStatus('pending'); setQuality(undefined); setTier(''); setCategory(''); switchTab('review')}}>
              审核待处理对话 <ArrowRight size={16}/></button>}
            {active === 'knowledge' && <Link className="admin-link" to="/ai" target="_blank" rel="noopener">前往 AI 问答 <ArrowRight size={16}/></Link>}
          </div>
          <div hidden={active !== 'data'} className="admin-stack">
          <section className="bg-dark-700 p-5">
            <div className="flex flex-wrap gap-3 items-center justify-between mb-5">
              <h3 className="text-lg font-semibold text-white">会话清洗</h3>
              <div className="flex flex-wrap items-center gap-3">
                <label className="text-sm text-gray-300">
                  对话间隔
                  <select value={windowMinutes} onChange={e => setWindowMinutes(Number(e.target.value))}
                    disabled={preprocessing || annotating || backgroundBusy} className="ml-2 bg-dark-600 rounded px-2 py-2 text-white"
                    title="超过此间隔另起一段，只对新消息生效">
                    {[1, 3, 5, 10, 15, 30, 60].map(n => <option key={n} value={n}>{n} 分钟</option>)}
                  </select>
                </label>
                <button
                  onClick={handleCleanOldData}
                  disabled={preprocessing || annotating || backgroundBusy}
                  className="px-4 py-2 text-rose-300 hover:bg-rose-500/10 rounded-lg text-sm flex items-center disabled:opacity-50 order-last"
                  title="清理2025年10月以前和群聊的旧数据"
                >
                  {preprocessing ? (
                    <Loader2 size={16} className="animate-spin mr-2" />
                  ) : (
                    <Trash2 size={16} className="mr-2" />
                  )}
                  清理旧数据
                </button>
                <button onClick={() => handlePreprocess(true)} disabled={preprocessing || annotating || backgroundBusy}
                  className="px-4 py-2 rounded-lg text-sm text-gray-200 border border-gray-500 hover:bg-dark-500 disabled:opacity-50">
                  预览下一批
                </button>
                <button
                  onClick={() => handlePreprocess(false)}
                  disabled={preprocessing || annotating || backgroundBusy}
                  className="px-4 py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded-lg text-sm font-medium flex items-center disabled:opacity-50"
                >
                  {preprocessing ? (
                    <Loader2 size={16} className="animate-spin mr-2" />
                  ) : (
                    <RefreshCw size={16} className="mr-2" />
                  )}
                  处理下一批
                </button>

              </div>
            </div>

            {report && (
              <div className="mb-4 p-4 bg-dark-600 rounded-lg text-sm text-gray-300" aria-live="polite">
                <div className="flex flex-wrap gap-x-5 gap-y-2">
                  <strong className="text-white">{report.preview ? '预览 · 未写入' : '本次清洗'}</strong>
                  <span>{report.processed} 个会话 · 间隔 {report.minutes} 分钟</span>
                  <span>扫描 {report.scanned || 0} 条</span>
                  <span className="text-green-400">保留 {report.kept || 0} 条</span>
                  <span>合并重发 {report.duplicate || 0} 条</span>
                  <span>已入库跳过 {report.existing || 0} 条</span>
                  <span>新增 {report.created} 段 · 续接 {report.extended || 0} 段</span>
                </div>
                <p className="mt-2 text-xs text-gray-400">
                  过滤明细　过短 {report.short || 0} · 闲聊 {report.chitchat || 0} · 广告 {report.spam || 0}
                  {' · '}系统 {report.system || 0} · 媒体 {report.media || 0} · 敏感 {report.sensitive || 0}
                  {' · '}已拒绝 {report.rejected || 0}　｜　共检测到 {report.masked || 0} 条含敏感信息的消息
                </p>
              </div>
            )}

            {error ? (
              <div className="bg-red-900/30 border border-red-700 text-red-300 p-4 rounded-lg">
                <p className="text-sm font-medium mb-1">加载失败</p>
                <p className="text-xs">{error}</p>
                <button
                  onClick={loadStats}
                  className="mt-2 px-3 py-1 bg-red-700 hover:bg-red-800 text-white rounded text-sm"
                >
                  重试
                </button>
              </div>
            ) : stats ? (
              <>
                {/* 会话处理进度（主要指标） */}
                <div className="mb-4">
                  <div className="flex items-center justify-between text-sm text-gray-400 mb-2">
                    <span>会话处理进度</span>
                    <span>{stats.sessions.processed} / {stats.sessions.total} 个会话已处理</span>
                  </div>
                  <div className="w-full bg-dark-600 rounded-full h-3">
                    <div
                      className="bg-gradient-to-r from-indigo-500 to-teal-400 h-2 rounded-full transition-all duration-500"
                      style={{ width: `${stats.sessions.total > 0 ? (stats.sessions.processed / stats.sessions.total) * 100 : 0}%` }}
                    />
                  </div>
                  {stats.sessions.unprocessed > 0 && (
                    <p className="text-xs text-yellow-400 mt-1">
                      还有 {stats.sessions.unprocessed} 个会话未处理，点击"一键处理全部"自动完成
                    </p>
                  )}
                </div>

                <div className="admin-metrics grid grid-cols-2 lg:grid-cols-5 gap-3">
                  <div className="bg-dark-600 p-4 rounded-lg">
                    <p className="text-sm text-gray-400 mb-1">总会话</p>
                    <p className="text-2xl font-bold text-white">{stats.sessions.total}</p>
                    <p className="text-xs text-gray-500 mt-1">
                      原始消息 {stats.raw_chats.total.toLocaleString()} 条
                    </p>
                  </div>
                  <div className="bg-dark-600 p-4 rounded-lg">
                    <p className="text-sm text-gray-400 mb-1">待清洗会话</p>
                    <p className="text-2xl font-bold text-yellow-400">{stats.sessions.unprocessed}</p>
                    <p className="text-xs text-gray-500 mt-1">
                      含新增或补录消息
                    </p>
                  </div>
                  <div className="bg-dark-600 p-4 rounded-lg">
                    <p className="text-sm text-gray-400 mb-1">暂存区对话</p>
                    <p className="text-2xl font-bold text-white">{stats.staging_conversations.total}</p>
                    <p className="text-xs text-gray-500 mt-1">
                      待审核: {stats.staging_conversations.pending}
                    </p>
                  </div>
                  <div className="bg-dark-600 p-4 rounded-lg">
                    <p className="text-sm text-gray-400 mb-1">已通过</p>
                    <p className="text-2xl font-bold text-green-400">{stats.staging_conversations.approved}</p>
                  </div>
                  <div className="bg-dark-600 p-4 rounded-lg">
                    <p className="text-sm text-gray-400 mb-1">已拒绝</p>
                    <p className="text-2xl font-bold text-red-400">{stats.staging_conversations.rejected}</p>
                  </div>
                </div>
              </>
            ) : (
              <p className="text-gray-500">加载统计中...</p>
            )}
          </section>
            <JobCenter windowMinutes={windowMinutes} disabled={preprocessing || annotating}
              onChange={setBackgroundBusy} refresh={() => { loadStats(); if (active === 'review') loadConversations(1) }} />
            <DataQualityPanel stats={stats} disabled={annotating || preprocessing || loading}
              onInspect={(filter, label) => {
                setSelectedStatus('all')
                setCategory('')
                setTier('')
                setQuality({ filter, label })
                switchTab('review')
              }} />
          </div>
          <div hidden={active !== 'review'} className="admin-stack">
          {(active === 'review' || annotating) && user?.role === 'admin' && (
            <AnnotationPanel stats={stats} selected={selectedConversations} disabled={preprocessing || loading || backgroundBusy}
              running={annotating} setRunning={setAnnotating}
              refresh={async () => {
                setSelectedConversations(new Set())
                await Promise.all([loadStats(), loadConversations(1)])
              }}
            />
          )}

          <fieldset disabled={annotating || preprocessing} className="min-w-0 scroll-mt-4">
          {quality && (
            <div className="flex items-center flex-wrap gap-3 bg-sky-500/10 text-sky-200 text-sm mb-3 rounded-lg px-4 py-3">
              <strong>{issueNames[quality.filter.issue]}</strong>
              <span>{quality.label} · 筛选后 {totalItems} 段</span>
              <button className="ml-auto flex gap-1 items-center" onClick={() => setQuality(undefined)}>
                <X size={14} /> 清除排查条件
              </button>
            </div>
          )}
          {listFailed && <p role="alert" className="text-amber-300 mb-3">暂存列表加载失败。
            <button onClick={() => loadConversations(1)} className="underline">重试</button></p>}
          {/* Filters and Batch Actions */}
          <div className="bg-dark-700 p-4 rounded-lg shadow-lg mb-6 flex flex-wrap items-center gap-4">
            <div className="flex items-center gap-2">
              <label className="text-gray-400 text-sm">状态:</label>
              <select
                value={selectedStatus}
                onChange={(e) => setSelectedStatus(e.target.value as any)}
                className="bg-dark-600 border border-dark-500 text-white text-sm rounded-lg focus:ring-accent-primary focus:border-accent-primary p-2"
              >
                <option value="pending">待审核</option>
                <option value="approved">已通过</option>
                <option value="rejected">已拒绝</option>
                <option value="all">全部</option>
              </select>
            </div>

            <select aria-label="质量分级" value={tier} onChange={e => setTier(e.target.value as AnnotationTier | '')}
              className="bg-dark-600 border border-dark-500 text-white text-sm rounded-lg p-2">
              <option value="">全部分级</option>
              {Object.entries(tierNames).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select>
            <select aria-label="业务分类" value={category} onChange={e => setCategory(e.target.value)}
              className="bg-dark-600 border border-dark-500 text-white text-sm rounded-lg p-2">
              <option value="">全部分类</option>
              {CATEGORY_OPTIONS.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            {selectedConversations.size > 0 && (
              <div className="flex items-center gap-2 ml-auto">
                <span className="text-gray-400 text-sm">{selectedConversations.size} 项已选择:</span>
                <button
                  onClick={() => handleBatchAction('approve')}
                  className="px-3 py-1.5 bg-green-600 hover:bg-green-700 text-white rounded-lg text-sm flex items-center gap-1"
                >
                  <CheckCircle2 size={16} /> 批量通过
                </button>
                <button
                  onClick={() => handleBatchAction('reject')}
                  className="px-3 py-1.5 bg-red-600 hover:bg-red-700 text-white rounded-lg text-sm flex items-center gap-1"
                >
                  <XCircle size={16} /> 批量拒绝
                </button>
                <button
                  onClick={() => handleBatchAction('delete')}
                  className="px-3 py-1.5 bg-red-800 hover:bg-red-900 text-white rounded-lg text-sm flex items-center gap-1"
                >
                  <Trash2 size={16} /> 批量删除
                </button>
              </div>
            )}
          </div>

          {/* Conversations List */}
          {conversations.length === 0 && !loading ? (
            <div className="p-8 text-center text-gray-500">
              <Settings size={32} className="mx-auto mb-2 opacity-50" />
              <p className="text-sm">{listFailed ? '暂时无法显示对话。' : '暂无符合当前筛选条件的对话。'}</p>
            </div>
          ) : (
            <div className="space-y-4">
              {conversations.map((conv) => (
                <StagingItem
                  key={conv.id}
                  conversation={conv}
                  isSelected={selectedConversations.has(conv.id)}
                  isExpanded={selectedDetail === conv.id}
                  showOriginal={showOriginal}
                  onToggleSelect={() => handleToggleSelect(conv.id)}
                  onViewDetail={() => handleViewDetail(conv.id)}
                  onApprove={handleApprove}
                  onReject={handleReject}
                  onToggleOriginal={() => setShowOriginal(!showOriginal)}
                />
              ))}

              {/* 分页控件 */}
              {totalPages > 1 && (
                <div className="flex items-center justify-center gap-4 py-4 border-t border-dark-600">
                  <button
                    onClick={() => loadConversations(currentPage - 1)}
                    disabled={currentPage <= 1 || loading}
                    className="px-4 py-2 bg-dark-600 hover:bg-dark-500 text-white rounded-lg text-sm flex items-center gap-1 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    <ChevronLeft size={16} /> 上一页
                  </button>
                  <span className="text-gray-400 text-sm">
                    第 {currentPage} / {totalPages} 页 (共 {totalItems} 条)
                  </span>
                  <button
                    onClick={() => loadConversations(currentPage + 1)}
                    disabled={currentPage >= totalPages || loading}
                    className="px-4 py-2 bg-dark-600 hover:bg-dark-500 text-white rounded-lg text-sm flex items-center gap-1 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    下一页 <ChevronRight size={16} />
                  </button>
                </div>
              )}

              {loading && (
                <div className="p-4 text-center">
                  <Loader2 size={24} className="animate-spin text-accent-primary mx-auto" />
                  <p className="text-gray-500 text-sm mt-2">加载中...</p>
                </div>
              )}
            </div>
          )}
          </fieldset>
          </div>
          {(knowledgeOpened || active === 'knowledge') && <div hidden={active !== 'knowledge'} className="admin-stack">
            <StandardsPanel />
            <MediaPanel />
            <RetrievalEvaluation />
          </div>}
          {active === 'training' && <div className="admin-stack">
            <section className="p-6 flex flex-wrap items-center gap-5 justify-between">
              <div><h3 className="text-lg text-white font-semibold">训练样本</h3>
                <p className="text-sm text-gray-400 mt-2">审核通过 {stats?.staging_conversations.approved.toLocaleString() ?? '—'} 段。导出前还需核实来源、脱敏和逐条授权。</p></div>
              <div className="flex gap-4 flex-wrap">
                <button className="admin-link" onClick={()=>{setQuality(undefined); setSelectedStatus('approved'); setCategory(''); setTier(''); switchTab('review')}}>查看已通过对话</button>
                <Link className="admin-primary" to="/export">导出训练数据 <ArrowRight size={16}/></Link>
              </div>
            </section>
            <FineTunePanel />
          </div>}
          {active === 'system' && <div className="admin-stack">
            <SecurityPanel />
            <ObservabilityPanel />
            <ReleasePanel />
          </div>}
        </div>
      </div>

      {/* Confirm Dialog */}
      <ConfirmDialog
        isOpen={confirmDialog.isOpen}
        title={confirmDialog.title}
        message={confirmDialog.message}
        variant="danger"
        onConfirm={confirmDialog.onConfirm}
        onCancel={() => setConfirmDialog({ ...confirmDialog, isOpen: false })}
      />
    </div>
  )
}

interface StagingItemProps {
  conversation: StagingConversation
  isSelected: boolean
  isExpanded: boolean
  showOriginal: boolean
  onToggleSelect: () => void
  onViewDetail: () => void
  onApprove: (id: number, category?: string, trainingAllowed?: boolean) => void
  onReject: (id: number) => void
  onToggleOriginal: () => void
}

function StagingItem({
  conversation,
  isSelected,
  isExpanded,
  showOriginal,
  onToggleSelect,
  onViewDetail,
  onApprove,
  onReject,
  onToggleOriginal,
}: StagingItemProps) {
  const [trainingAllowed, setTrainingAllowed] = useState(false)
  const category = conversation.human_category || conversation.auto_category
  const getCategoryColor = (category?: string) => {
    const option = CATEGORY_OPTIONS.find(opt => opt.id === category)
    return option ? option.color : 'bg-gray-600'
  }

  return (
    <div className={cn(
      "bg-dark-700 p-5 rounded-lg shadow-md border",
      isSelected ? "border-accent-primary" : "border-dark-600",
      conversation.status === 'approved' && 'border-green-600/50',
      conversation.status === 'rejected' && 'border-red-600/50',
    )}>
      <div className="flex items-start mb-4">
        <input
          type="checkbox"
          checked={isSelected}
          onChange={onToggleSelect}
          className="h-5 w-5 text-accent-primary rounded border-gray-500 focus:ring-accent-primary bg-dark-500 mr-3 mt-1"
        />
        <div className="flex-1">
          <div className="flex items-center justify-between mb-2">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-sm text-gray-400">会话ID: {conversation.session_id}</span>
              {conversation.auto_quality_score !== null && (
                <span className="px-2 py-0.5 text-xs rounded-full bg-blue-600/30 text-blue-300">
                  {conversation.auto_flags?.score_source === 'llm' ? '模型精评' : conversation.auto_flags?.score_source === 'rules' ? '规则初筛' : '历史评分'} {conversation.auto_quality_score?.toFixed(2)}
                </span>
              )}
              {category && (
                <span className={cn("px-2 py-0.5 text-xs rounded-full", getCategoryColor(category))}>
                  {CATEGORY_OPTIONS.find(c => c.id === category)?.name || category}
                </span>
              )}
              {conversation.status === 'pending' && <span className="px-2 py-0.5 text-xs rounded-full bg-yellow-600/30 text-yellow-300">待审核</span>}
              {conversation.status === 'approved' && <span className="px-2 py-0.5 text-xs rounded-full bg-green-600/30 text-green-300">已通过</span>}
              {conversation.status === 'rejected' && <span className="px-2 py-0.5 text-xs rounded-full bg-red-600/30 text-red-300">已拒绝</span>}
            </div>
            <span className="text-xs text-gray-500">
              {conversation.start_time
                ? formatDateTime(conversation.start_time)  // 时间戳是秒级
                : conversation.created_at
                  ? formatDateTime(conversation.created_at)
                  : ''}
            </span>
          </div>

          {/* 对话内容 */}
          <div className="mb-3">
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-3">
                <button
                  onClick={onToggleOriginal}
                  className="text-xs text-gray-400 hover:text-gray-300 flex items-center gap-1"
                >
                  {showOriginal ? <EyeOff size={14} /> : <Eye size={14} />}
                  {showOriginal ? '显示清洗后' : conversation.auto_flags?.rule_version ? '逐条对照' : '显示原始'}
                </button>
                {conversation.start_time && conversation.end_time && (
                  <span className="text-xs text-gray-500">
                    时间: {formatDateTime(conversation.start_time)} - {formatDateTime(conversation.end_time)}
                  </span>
                )}
              </div>
            </div>
            <p className="text-gray-200 whitespace-pre-wrap text-sm bg-dark-600 p-3 rounded">
              {showOriginal ? conversation.original_text : (conversation.cleaned_text || conversation.original_text)}
            </p>
          </div>

          <AssessmentDetail flags={conversation.auto_flags} />
          {/* Q&A 预览 */}
          {(conversation.auto_question || conversation.human_question) && (
            <div className="mb-3 bg-dark-600 p-3 rounded text-sm">
              <p className="text-gray-400 mb-1">Q: {conversation.human_question || conversation.auto_question}</p>
              {(conversation.auto_answer || conversation.human_answer) && (
                <p className="text-gray-300">A: {conversation.human_answer || conversation.auto_answer}</p>
              )}
            </div>
          )}

          {/* 展开详情 */}
          {isExpanded && (
            <StagingDetail stagingId={conversation.id} />
          )}
        </div>
      </div>

      {/* Actions */}
      {isExpanded && (
        <label className="flex gap-2 items-center text-sm text-amber-200">
          <input type="checkbox" checked={trainingAllowed} onChange={e => setTrainingAllowed(e.target.checked)} />
          已核实本条来自真实客户、允许用于训练、内容已脱敏且答复正确。选择分类通过时同步授权训练（仅管理员）。
        </label>
      )}
      <div className="flex flex-wrap gap-2 mt-4 justify-end">
        <button
          onClick={onViewDetail}
          className="px-4 py-2 bg-dark-600 hover:bg-dark-500 text-gray-300 rounded-lg text-sm flex items-center gap-1"
        >
          <Eye size={16} /> {isExpanded ? '收起' : '查看详情'}
        </button>
        <span className="self-center text-gray-400 text-xs">选择分类并通过</span>
        {CATEGORY_OPTIONS.map(cat => (
          <button
            key={cat.id}
            onClick={() => {
              onApprove(conversation.id, cat.id, isExpanded && trainingAllowed)
              setTrainingAllowed(false)
            }}
            className={cn(
              "px-3 py-1.5 rounded-lg text-xs text-white",
              cat.color,
              conversation.human_category === cat.id && conversation.status === 'approved' ? 'ring-2 ring-offset-2 ring-offset-dark-700 ring-white' : ''
            )}
          >
            {cat.name}
          </button>
        ))}
        <button
          onClick={() => onReject(conversation.id)}
          className="px-4 py-2 bg-red-600 hover:bg-red-700 text-white rounded-lg text-sm flex items-center gap-1"
        >
          <XCircle size={16} /> 拒绝
        </button>
      </div>
    </div>
  )
}

function StagingDetail({ stagingId }: { stagingId: number }) {
  const [detail, setDetail] = useState<any>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    getStagingDetail(stagingId).then(data => {
      setDetail(data)
      setLoading(false)
    }).catch(err => {
      console.error('Failed to load detail:', err)
      setLoading(false)
    })
  }, [stagingId])

  if (loading) {
    return <div className="p-4 text-center"><Loader2 size={20} className="animate-spin mx-auto" /></div>
  }

  if (!detail) {
    return <div className="p-4 text-gray-500 text-sm">加载失败</div>
  }

  return (
    <div className="mt-4 p-4 bg-dark-600 rounded-lg">
      <h4 className="text-sm font-medium text-gray-300 mb-3">原始消息对照</h4>
      <div className="space-y-2 max-h-60 overflow-y-auto">
        {detail.original_messages?.map((msg: any, idx: number) => (
          <div key={idx} className="text-xs bg-dark-700 p-2 rounded">
            <div className="flex items-center justify-between mb-1">
              <span className="text-gray-400">{msg.sender_name || (msg.is_sender ? '我' : '对方')}:</span>
              {msg.timestamp && (
                <span className="text-gray-500">
                  {formatDateTime(msg.timestamp)}
                </span>
              )}
            </div>
            <span className="text-gray-300">{msg.content}</span>
            {msg.clean_content && msg.clean_content !== msg.content && (
              <div className="text-gray-500 mt-1">清洗后: {msg.clean_content}</div>
            )}
          </div>
        ))}
      </div>
    </div>
  )
}
