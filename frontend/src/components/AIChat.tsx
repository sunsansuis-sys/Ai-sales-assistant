import { useState, useRef, useEffect, useLayoutEffect } from 'react'
import { Send, Sparkles, X, Pencil, RefreshCw, ThumbsDown, History, Plus, Trash2 } from 'lucide-react'
import { cn } from '../utils'
import { useToast } from '../contexts/ToastContext'
import api, {authorizedFetch} from '../api'
import { priorQuestions, originalTurn } from '../ragHistory'
import AgentWorkflow from './AgentWorkflow'
import { submitJob } from '../jobs'
import { useAuth } from '../contexts/AuthContext'
import RetrievalSources, { type KnowledgeSource, type RetrievalTrace, type ToolTrace } from './RetrievalSources'

interface AIChatProps {
  sessionId?: string
  onClose: () => void
  onJumpToMessage?: (sessionId: string, messageId?: number) => void
}

interface Message {
  traceId?: string
  role: 'user' | 'assistant'
  content: string
  sources?: KnowledgeSource[]
  retrieval?: RetrievalTrace | ToolTrace
  timestamp: number
  calculation?: boolean
  origin?: number
}

interface ConvSummary {
  id: number
  title: string | null
  session_id: string | null
  message_count: number
  updated_at: string | null
}

export default function AIChat({ sessionId, onClose, onJumpToMessage }: AIChatProps) {
  const { user } = useAuth()
  const [messages, setMessages] = useState<Message[]>([])
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(false)
  const [mode, setMode] = useState<RetrievalTrace['mode']>('hybrid')
  const [useRerank, setUseRerank] = useState(true)
  const [agentOpen, setAgentOpen] = useState(false)
  const [useTools, setUseTools] = useState(false)
  const [topK, setTopK] = useState(5)
  const [preview, setPreview] = useState<{ retrieval: RetrievalTrace; sources: KnowledgeSource[] } | null>(null)
  const [searching, setSearching] = useState(false)
  const [convId, setConvId] = useState<number | null>(null)
  const [useHistory, setUseHistory] = useState(true)
  const attachTrace = (response: Response) => {
    const traceId = response.headers.get('X-Trace-ID')
    if (!traceId || !/^[a-f0-9]{32}$/.test(traceId)) return
    setMessages(prev => {
      const last = prev[prev.length-1]
      if (last?.role !== 'assistant') return prev
      return [...prev.slice(0,-1), { ...last, traceId }]
    })
  }
  const applyAudit = (audit: RetrievalTrace['audit']) => setMessages(prev => {
    const last = prev[prev.length - 1]
    if (!last?.retrieval || last.retrieval.mode === 'tools') return prev
    return [...prev.slice(0, -1), { ...last, retrieval: { ...last.retrieval, audit } }]
  })
  const options = {
    mode, use_rerank: useRerank, top_k: topK, session_id: sessionId || null,
    history: useHistory ? priorQuestions(messages) : [],
  }
  useEffect(() => setPreview(null), [input, sessionId, mode, useRerank, topK, useTools, useHistory, convId])

  const messageList = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const [showLatest, setShowLatest] = useState(false)

  // ==== 对话历史持久化 ====
  const [convs, setConvs] = useState<ConvSummary[]>([])
  const [showHistory, setShowHistory] = useState(false)
  const messagesRef = useRef<Message[]>([])
  const convIdRef = useRef<number | null>(null)
  const [saveTick, setSaveTick] = useState(0)

  useEffect(() => { messagesRef.current = messages }, [messages])
  useEffect(() => { convIdRef.current = convId }, [convId])
  // 回答结束后触发保存：此时 messages 已完成提交，ref 一定是最新的
  useEffect(() => { if (saveTick > 0) saveConversation() }, [saveTick])

  const refreshConvs = async () => {
    try {
      const r = await authorizedFetch('/api/ai-chat/conversations')
      if (r.ok) setConvs((await r.json()).filter((c:ConvSummary)=>c.session_id===(sessionId||null)))
    } catch { /* 忽略 */ }
  }

  useEffect(() => { refreshConvs() }, [])

  const saveConversation = async () => {
    const msgs = messagesRef.current
    if (!msgs.length) return
    const payload = JSON.stringify({ messages: msgs, session_id: sessionId || null })
    try {
      if (convIdRef.current == null) {
        const r = await authorizedFetch('/api/ai-chat/conversations', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: payload,
        })
        if (r.ok) { const j = await r.json(); setConvId(j.id) }
      } else {
        await authorizedFetch(`/api/ai-chat/conversations/${convIdRef.current}`, {
          method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: payload,
        })
      }
      refreshConvs()
    } catch { /* 保存失败不打断对话 */ }
  }

  const loadConversation = async (id: number) => {
    if (loading || searching) return
    setSearching(true)
    try {
      const r = await authorizedFetch(`/api/ai-chat/conversations/${id}`)
      if (!r.ok) return
      const j = await r.json()
      following.current = true
      setMessages(j.messages || [])
      setConvId(id)
    } catch { /* 忽略 */ }
    finally { setSearching(false) }
    setShowHistory(false)
  }

  const newConversation = () => {
    if (loading || searching) return
    following.current = true
    setMessages([])
    setConvId(null)
    setShowHistory(false)
  }

  const deleteConversation = async (id: number, e: React.MouseEvent) => {
    e.stopPropagation()
    if (loading || searching) return
    try {
      await authorizedFetch(`/api/ai-chat/conversations/${id}`, { method: 'DELETE' })
      if (id === convId) { setConvId(null); setMessages([]) }
      refreshConvs()
      showToast('已删除历史会话', 'success')
    } catch {
      showToast('删除失败', 'error')
    }
  }

  const { showToast } = useToast()
  
  // 确认弹窗状态
  const [confirmConfig, setConfirmConfig] = useState<{
    isOpen: boolean
    title: string
    message: string
    onConfirm: () => void
  }>({
    isOpen: false,
    title: '',
    message: '',
    onConfirm: () => {}
  })

  const scrollToBottom = () => {
    const list = messageList.current
    if (list) list.scrollTop = list.scrollHeight
    following.current = true
    setShowLatest(false)
  }

  useLayoutEffect(() => {
    if (following.current) scrollToBottom()
  }, [messages])

  const retrieveOnly = async () => {
    if (loading || searching || !input.trim()) return
    setSearching(true)
    setPreview(null)
    try {
      const result = await api.post('/knowledge/retrieve', { ...options, query: input.trim() })
      setPreview(result.data)
    } catch {
      showToast('检索失败，请检查知识库服务。', 'error')
    } finally {
      setSearching(false)
    }
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!input.trim() || loading || searching) return

    const userMessage: Message = {
      role: 'user',
      content: input.trim(),
      calculation: useTools,
      timestamp: Date.now() / 1000
    }

    following.current = true
    setMessages(prev => [...prev, userMessage])
    const question = input.trim()
    setInput('')
    setLoading(true)

    // 添加空的 assistant 消息用于流式填充
    const assistantMessage: Message = {
      role: 'assistant',
      content: '',
      timestamp: Date.now() / 1000
    }
    setMessages(prev => [...prev, assistantMessage])

    try {
      const response = await authorizedFetch('/api/knowledge/ask/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question,
          ...(useTools ? { use_tools: true } : options)
        })
      })

      attachTrace(response)
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`)
      }

      const reader = response.body?.getReader()
      const decoder = new TextDecoder()

      if (!reader) throw new Error('No readable stream')

      let buffer = ''

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || '' // 保留未完成的行

        for (const line of lines) {
          const trimmed = line.trim()
          if (!trimmed.startsWith('data: ')) continue
          const data = trimmed.slice(6)

          if (data === '[DONE]') break

          try {
            const parsed = JSON.parse(data)
            
            if (parsed.type === 'audit') {
              applyAudit(parsed.audit)
            } else if (parsed.type === 'sources') {
              // 更新最后一条 assistant 消息的 sources
              setMessages(prev => {
                const updated = [...prev]
                const last = updated[updated.length - 1]
                if (last.role === 'assistant') {
                  updated[updated.length - 1] = { ...last, sources: parsed.sources, retrieval: parsed.retrieval }
                }
                return updated
              })
            } else if (parsed.type === 'content') {
              // 逐 token 追加内容（不直接 mutate state，避免 StrictMode 双重渲染导致重复）
              setMessages(prev => {
                const updated = [...prev]
                const last = updated[updated.length - 1]
                if (last.role === 'assistant') {
                  updated[updated.length - 1] = { ...last, content: last.content + parsed.content }
                }
                return updated
              })
            } else if (parsed.type === 'error') {
              setMessages(prev => {
                const updated = [...prev]
                const last = updated[updated.length - 1]
                if (last.role === 'assistant') {
                  last.content = parsed.content
                }
                return updated
              })
            }
          } catch {
            // 忽略解析错误
          }
        }
      }
    } catch (error: any) {
      console.error('AI stream request failed:', error)
      setMessages(prev => {
        const updated = [...prev]
        const last = updated[updated.length - 1]
        if (last.role === 'assistant') {
          last.content = error.message==='HTTP 403' ? '请求被安全策略拦截，请检查会话授权或修改问题。' : '请求失败，请检查后端服务是否运行。'
        }
        return updated
      })
    } finally {
      setLoading(false)
      setSaveTick(t => t + 1)
    }
  }

  const handleRefine = async (index: number, feedback: string) => {
    if (loading || searching) return
    const origin = originalTurn(messages, index)
    if (origin < 0) return
    const originalQuestion = messages[origin].content.slice(0, 8000)
    setLoading(true)

    const refineMessage: Message = {
      role: 'user',
      content: `[优化反馈] ${feedback}`,
      timestamp: Date.now() / 1000
    }
    following.current = true
    setMessages(prev => [...prev, refineMessage])

    const assistantMessage: Message = {
      role: 'assistant',
      origin,
      content: '',
      timestamp: Date.now() / 1000
    }
    setMessages(prev => [...prev, assistantMessage])

    const refineQuestion = feedback.trim().slice(0, 2000)

    try {
      const response = await authorizedFetch('/api/knowledge/ask/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question: refineQuestion,
          ...options,
          history: useHistory ? priorQuestions(messages, origin) : [],
          original_question: originalQuestion || undefined
        })
      })

      attachTrace(response)
      if (!response.ok) throw new Error(`HTTP ${response.status}`)

      const reader = response.body?.getReader()
      const decoder = new TextDecoder()
      if (!reader) throw new Error('No readable stream')

      let buffer = ''
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          const trimmed = line.trim()
          if (!trimmed.startsWith('data: ')) continue
          const data = trimmed.slice(6)
          if (data === '[DONE]') break

          try {
            const parsed = JSON.parse(data)
            if (parsed.type === 'audit') {
              applyAudit(parsed.audit)
            } else if (parsed.type === 'sources') {
              setMessages(prev => {
                const updated = [...prev]
                const last = updated[updated.length - 1]
                if (last.role === 'assistant') updated[updated.length - 1] = { ...last, sources: parsed.sources, retrieval: parsed.retrieval }
                return updated
              })
            } else if (parsed.type === 'content' || parsed.type === 'error') {
              setMessages(prev => {
                const updated = [...prev]
                const last = updated[updated.length - 1]
                if (last.role === 'assistant') {
                  updated[updated.length - 1] = { ...last, content: last.content + parsed.content }
                }
                return updated
              })
            }
          } catch {}
        }
      }
    } catch {
      setMessages(prev => {
        const updated = [...prev]
        const last = updated[updated.length - 1]
        if (last.role === 'assistant') last.content = '重新生成失败，请重试。'
        return updated
      })
    } finally {
      setLoading(false)
      setSaveTick(t => t + 1)
    }
  }

  if (agentOpen && user) return <AgentWorkflow key={user.id} sessionId={sessionId} back={() => setAgentOpen(false)} />

  return (
    <div className="flex-1 min-h-0 flex flex-col bg-dark-800 animate-fade-in h-full overflow-clip">
      {/* 头部 */}
      <header className="h-16 px-4 sm:px-6 flex items-center justify-between border-b border-dark-600 bg-dark-800/80 backdrop-blur-sm flex-shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-full bg-gradient-to-br from-accent-primary to-accent-secondary flex items-center justify-center">
            <Sparkles size={20} className="text-white" />
          </div>
          <div>
            <h2 className="font-medium text-white">客服智能助手</h2>
            <p className="text-xs text-gray-500">
              快速检索商品知识 · 售后政策 · 活动优惠
              {sessionId && ' · 当前会话'}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-1 relative">
          <button
            disabled={loading || searching}
            onClick={newConversation}
            className="p-2 rounded-lg hover:bg-dark-600 text-gray-400 hover:text-white transition-colors flex items-center gap-1 text-xs"
            title="开始新对话（当前对话已自动保存）"
          >
            <Plus size={16} />
            <span className="hidden sm:inline">新对话</span>
          </button>
          <button
            onClick={() => { setShowHistory(v => !v); if (!showHistory) refreshConvs() }}
            className={cn(
              'p-2 rounded-lg hover:bg-dark-600 text-gray-400 hover:text-white transition-colors flex items-center gap-1 text-xs',
              showHistory && 'bg-dark-600 text-white'
            )}
            title="历史对话"
          >
            <History size={16} />
            <span className="hidden sm:inline">历史 {convs.length > 0 ? `(${convs.length})` : ''}</span>
          </button>

          {showHistory && (
            <div className="absolute right-0 top-full mt-2 w-80 max-h-96 overflow-y-auto bg-dark-700 border border-dark-600 rounded-xl shadow-2xl z-50 p-2">
              <div className="flex items-center justify-between px-2 py-1.5">
                <span className="text-xs text-gray-400">历史对话 · 自动保存</span>
                <button onClick={newConversation} className="text-xs text-accent-primary hover:underline">+ 新建</button>
              </div>
              {convs.length === 0 ? (
                <p className="text-xs text-gray-500 text-center py-6">暂无历史，提问一次即可自动记录</p>
              ) : (
                <div className="space-y-1">
                  {convs.map(c => (
                    <div
                      key={c.id}
                      onClick={() => loadConversation(c.id)}
                      className={cn(
                        'group flex items-start gap-2 px-2 py-2 rounded-lg cursor-pointer hover:bg-dark-600 transition-colors',
                        c.id === convId && 'bg-dark-600 ring-1 ring-accent-primary/40'
                      )}
                    >
                      <Sparkles size={14} className="mt-0.5 text-accent-primary/60 flex-shrink-0" />
                      <div className="min-w-0 flex-1">
                        <p className="text-sm text-gray-200 truncate">{c.title || '未命名对话'}</p>
                        <p className="text-xs text-gray-500 mt-0.5">
                          {c.message_count} 条消息 · {c.updated_at ? new Date(c.updated_at + 'Z').toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : ''}
                        </p>
                      </div>
                      <button
                        onClick={(e) => deleteConversation(c.id, e)}
                        className="opacity-0 group-hover:opacity-100 p-1 text-gray-500 hover:text-red-400 transition-all flex-shrink-0"
                        title="删除此会话"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {user?.role==='admin' && <button
            onClick={onClose}
            className="p-2 rounded-lg hover:bg-dark-600 text-gray-400 hover:text-white transition-colors"
          >
            <X size={18} />
          </button>}
        </div>
      </header>

      {/* 消息列表 */}
      <div className="relative flex-1 min-h-0">
      <div ref={messageList} aria-label="对话消息" tabIndex={0}
        onScroll={({ currentTarget: list }) => {
          following.current = list.scrollHeight - list.clientHeight - list.scrollTop < 32
          setShowLatest(!following.current)
        }}
        className="h-full overflow-y-auto overscroll-contain overflow-x-hidden px-4 sm:px-6 py-4">
        {messages.length === 0 ? (
          <div className="flex items-center justify-center min-h-full">
            <div className="text-center text-gray-500 max-w-md">
              <Sparkles size={48} className="mx-auto mb-4 opacity-30" />
              <h3 className="text-lg font-medium text-gray-400 mb-2">客服智能助手</h3>
              <p className="text-sm mb-4">
                基于聊天记录与知识库，快速检索商品、订单和售后信息
              </p>

              {/* 构建知识库按钮 */}
              {user?.role === 'admin' && <div className="flex flex-col gap-2 mb-4">
                <button
                  onClick={() => {
                    setConfirmConfig({
                      isOpen: true,
                      title: '从标注数据构建知识库',
                      message: '将使用已通过的对话替换旧标注分块，保留原始聊天分块。已配置向量服务时会发送脱敏内容，可能计费。未配置时只建立关键词索引。确认重建吗？',
                      onConfirm: async () => {
                        setConfirmConfig(prev => ({ ...prev, isOpen: false }))
                        try {
                          const job = await submitJob({ kind: 'knowledge' })
                          showToast('已提交任务 #' + job.id + '，请在后台管理查看进度。', 'success')
                        } catch (error: any) {
                          showToast('构建失败：' + (error.response?.data?.detail || error.message), 'error')
                        }
                      }
                    })
                  }}
                  className="px-4 py-2 bg-accent-primary/20 text-accent-primary rounded-lg hover:bg-accent-primary/30 transition-colors text-sm border border-accent-primary/20"
                >
                  <div className="flex items-center justify-center gap-2">
                    <span className="text-base">📋</span>
                    <span>从标注数据构建知识库</span>
                  </div>
                </button>
              </div>}

              <div className="space-y-2 text-left">
                <p className="text-xs text-gray-600">试试问：</p>
                {[
                  '现在下单有什么优惠活动？',
                  '客户说太贵了怎么回复？',
                  '这款面霜孕妇能用吗？',
                  '退款流程是什么？',
                  '退货的运费谁承担？'
                ].map((q, i) => (
                  <button
                    key={i}
                    onClick={() => setInput(q)}
                    className="block w-full px-3 py-2 text-sm text-left text-gray-400 bg-dark-700 rounded-lg hover:bg-dark-600 transition-colors"
                  >
                    {q}
                  </button>
                ))}
              </div>
            </div>
          </div>
        ) : (
          <div className="space-y-4">
            {messages.map((message, index) => (
              <ChatMessage key={index} message={message} isStreaming={loading && index === messages.length - 1 && message.role === 'assistant'} onJumpToMessage={onJumpToMessage} onRefine={feedback => handleRefine(index, feedback)} />
            ))}
          </div>
        )}
      </div>

      {showLatest && messages.length > 0 && <button onClick={scrollToBottom}
        className="absolute bottom-3 left-1/2 -translate-x-1/2 rounded-full border border-dark-500 bg-dark-700 px-4 py-2 text-xs text-white shadow-lg">
        回到最新消息 ↓
      </button>}
      </div>
      {/* 输入框 */}
      <form onSubmit={handleSubmit} className="p-4 border-t border-dark-600 flex-shrink-0 max-h-[45dvh] overflow-y-auto">
        {preview && (
          <div className="mb-3 max-h-[38vh] overflow-y-auto rounded-xl border border-dark-500 bg-dark-800 p-3">
            <div className="flex items-center justify-between text-sm text-gray-200">
              <span>检索预览 · {preview.sources.length} 条结果 · 未生成回答</span>
              <button type="button" aria-label="关闭检索预览" onClick={() => setPreview(null)}><X size={16} /></button>
            </div>
            <RetrievalSources sources={preview.sources} trace={preview.retrieval} onJumpToMessage={onJumpToMessage} />
          </div>
        )}
        <fieldset disabled={loading || searching} className="flex flex-wrap items-center gap-3 text-xs mb-3 text-gray-300">
          {user && <button type="button" className="rounded-lg px-3 py-1.5 bg-sky-500/15 text-sky-200"
            onClick={() => setAgentOpen(true)}>销售 Agent</button>}
          {user?.role!=='user' && <label className="flex items-center gap-1.5 text-sky-200">
            <input type="checkbox" checked={useTools} onChange={e => setUseTools(e.target.checked)} />销售计算
          </label>}
          {useTools ? <span className="text-gray-400">只计算当前问题，使用已配置的模型服务。请写明金额、日期或尺寸，避免填写个人信息。</span> : <>
          <select aria-label="检索方式" value={mode} className="rounded-lg px-2 py-1.5 bg-dark-700"
            onChange={e => setMode(e.target.value as RetrievalTrace['mode'])}>
            <option value="hybrid">混合检索</option>
            <option value="bm25">关键词 BM25</option>
            <option value="vector">向量检索</option>
          </select>
          <select aria-label="来源数量" value={topK} onChange={e => setTopK(Number(e.target.value))}
            className="rounded-lg px-2 py-1.5 bg-dark-700">
            {[1, 3, 5, 10, 20].map(n => <option key={n} value={n}>最多 {n} 条</option>)}
          </select>
          <label className="flex items-center gap-1.5">
            <input type="checkbox" checked={useRerank} onChange={e => setUseRerank(e.target.checked)} />精排
          </label>
          <label className="flex items-center gap-1.5" title="短追问最多参考最近六次提问中的型号和业务主题">
            <input type="checkbox" checked={useHistory} onChange={e => setUseHistory(e.target.checked)} />多轮关联
          </label>
          <span className="text-gray-400">{sessionId ? '限当前会话' : '全部知识库'}</span>
          <button type="button" className="ml-auto text-sky-300 disabled:opacity-50" disabled={!input.trim()}
            onClick={retrieveOnly}>{searching ? '检索中…' : '仅检索'}</button>
          </>}
        </fieldset>
        {useTools && <div className="flex flex-wrap gap-2 mb-2">
          {[
            ['算实付', '商品小计119元，运费6元，满120减15，实付多少钱？'],
            ['比价格', '第一家128元，运费5元，第二家132元包邮，哪家更便宜？'],
            ['算日期', '5月30日离港，从次日起算10个自然日，哪天到？'],
            ['核尺寸', '货梯门高2.10米，展板高2.05米，底托10厘米，放得下吗？'],
            ['换单位', '360毫米等于多少米？'],
          ].map(([label, q]) => <button key={label} type="button" className="rounded px-2 py-1 text-xs bg-dark-700 text-sky-200 hover:bg-dark-600" onClick={() => setInput(q)}>{label}</button>)}
        </div>}
        <div className="flex gap-2 sm:gap-3">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="输入问题..."
            maxLength={2000}
            disabled={loading || searching}
            className="flex-1 min-w-0 px-3 sm:px-4 py-3 bg-dark-700 border border-dark-500 rounded-xl text-white placeholder-gray-500 focus:outline-none focus:border-accent-primary/50 transition-colors disabled:opacity-50"
          />
          <button
            type="submit"
            disabled={!input.trim() || loading || searching}
            className="px-3 sm:px-4 py-3 bg-accent-primary hover:bg-accent-secondary text-white rounded-xl transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex-shrink-0"
          >
            <Send size={18} />
          </button>
        </div>
      </form>
      
      {/* 自定义确认弹窗 */}
      <ConfirmDialog
        isOpen={confirmConfig.isOpen}
        title={confirmConfig.title}
        message={confirmConfig.message}
        onConfirm={confirmConfig.onConfirm}
        onCancel={() => setConfirmConfig(prev => ({ ...prev, isOpen: false }))}
      />
    </div>
  )
}

function ChatMessage({ message, isStreaming = false, onJumpToMessage, onRefine }: {
  message: Message
  isStreaming?: boolean
  onJumpToMessage?: (sessionId: string, messageId?: number) => void
  onRefine?: (feedback: string) => void
}) {
  const isUser = message.role === 'user'
  const [showFeedback, setShowFeedback] = useState(false)
  const [feedbackText, setFeedbackText] = useState('')

  return (
    <div className={cn('flex gap-3', isUser && 'flex-row-reverse')}>
      <div className={cn(
        'w-9 h-9 rounded-full flex items-center justify-center flex-shrink-0',
        isUser
          ? 'bg-gradient-to-br from-green-500 to-emerald-600'
          : 'bg-gradient-to-br from-accent-primary to-accent-secondary'
      )}>
        {isUser ? (
          <span className="text-white text-sm font-medium">我</span>
        ) : (
          <Sparkles size={16} className="text-white" />
        )}
      </div>

      <div className={cn('flex-1 min-w-0 max-w-[85%]', isUser && 'text-right')}>
        <div className={cn(
          'inline-block px-4 py-3 rounded-2xl text-sm text-left relative group',
          isUser
            ? 'bg-accent-primary text-white rounded-br-md'
            : 'bg-dark-600 text-gray-200 rounded-bl-md'
        )}>
          <p className="whitespace-pre-wrap break-words">
            {message.content}
            {isStreaming && <span className="inline-block w-1.5 h-4 bg-accent-primary ml-0.5 animate-pulse align-middle" />}
          </p>

          {/* 编辑/反馈按钮 */}
          {!isUser && !isStreaming && message.retrieval?.mode !== 'tools' && onRefine && (
            <button
              onClick={() => setShowFeedback(!showFeedback)}
              className="absolute top-2 right-2 p-1.5 rounded-lg bg-dark-500/80 hover:bg-dark-400 text-gray-500 hover:text-yellow-400 transition-all opacity-0 group-hover:opacity-100"
              title="反馈优化"
            >
              <Pencil size={12} />
            </button>
          )}
        </div>

        {/* 反馈面板 */}
        {showFeedback && !isUser && (
          <div className="mt-2 bg-dark-700 border border-dark-500 rounded-xl p-3 text-left animate-in fade-in slide-in-from-top-2 duration-200">
            <p className="text-xs text-gray-400 mb-2 flex items-center gap-1.5">
              <ThumbsDown size={12} />
              告诉 AI 哪里不好，它会重新生成
            </p>
            <textarea
              value={feedbackText}
              onChange={e => setFeedbackText(e.target.value)}
              placeholder="例如：回答太笼统，需要给出具体话术示例；或者：引用的数据不对应..."
              className="w-full bg-dark-800 border border-dark-600 text-gray-200 text-sm rounded-lg p-2.5 outline-none focus:ring-1 focus:ring-accent-primary/50 resize-none placeholder:text-gray-600"
              rows={2}
              autoFocus
            />
            <div className="flex justify-end gap-2 mt-2">
              <button
                onClick={() => { setShowFeedback(false); setFeedbackText('') }}
                className="px-3 py-1.5 text-xs text-gray-400 hover:text-white transition-colors"
              >
                取消
              </button>
              <button
                onClick={() => {
                  if (feedbackText.trim() && onRefine) {
                    onRefine(feedbackText.trim())
                    setShowFeedback(false)
                    setFeedbackText('')
                  }
                }}
                disabled={!feedbackText.trim()}
                className="px-3 py-1.5 text-xs bg-accent-primary text-white rounded-lg hover:bg-accent-secondary transition-colors flex items-center gap-1 disabled:opacity-40"
              >
                <RefreshCw size={12} />
                重新生成
              </button>
            </div>
          </div>
        )}

        {(message.traceId || message.retrieval || !!message.sources?.length) && <details className="mt-2 text-xs text-gray-400">
        <summary className="cursor-pointer hover:text-white">{message.sources?.[0]?.type === 'standard' ? '标准业务知识 · 查看依据' : '查看来源与检索详情（' + (message.sources?.length || 0) + '）'}</summary>
        {message.traceId && <div className="mt-2 text-[11px] text-gray-400 break-all">
          Trace ID <code className="select-all" title="可在后台 AI 可观测性面板查找">{message.traceId}</code>
        </div>}
        {(message.retrieval || message.sources?.length) ? (
          <RetrievalSources sources={message.sources || []} trace={message.retrieval} onJumpToMessage={onJumpToMessage} />
        ) : null}
        </details>}
      </div>
    </div>
  )
}

// 提取的确认弹窗组件
function ConfirmDialog({ 
  isOpen, 
  title, 
  message, 
  onConfirm, 
  onCancel 
}: { 
  isOpen: boolean
  title: string
  message: string
  onConfirm: () => void
  onCancel: () => void
}) {
  if (!isOpen) return null

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center animate-fade-in">
      <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={onCancel} />
      
      <div className="relative w-full max-w-sm bg-dark-900 border border-dark-600 rounded-2xl shadow-2xl overflow-hidden animate-scale-in mx-4">
        <div className="p-6">
          <h3 className="text-xl font-bold text-white mb-2">{title}</h3>
          <p className="text-gray-400 text-sm leading-relaxed">
            {message}
          </p>
        </div>
        
        <div className="px-6 py-4 border-t border-dark-600/50 bg-dark-800/50 flex flex-col-reverse sm:flex-row gap-3 sm:justify-end">
          <button
            onClick={onCancel}
            className="w-full sm:w-auto px-5 py-2.5 rounded-xl border border-dark-500 text-gray-300 hover:text-white hover:bg-dark-700/50 transition-all text-sm font-medium"
          >
            取消
          </button>
          <button
            onClick={onConfirm}
            className="w-full sm:w-auto px-5 py-2.5 rounded-xl bg-accent-primary/10 text-accent-primary hover:bg-accent-primary border border-accent-primary/20 hover:border-accent-primary hover:text-white transition-all text-sm font-medium shadow-sm"
          >
            确认执行
          </button>
        </div>
      </div>
    </div>
  )
}
