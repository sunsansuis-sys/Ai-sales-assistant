import { useCallback, useEffect, useState } from 'react'
import { Mic, RefreshCw, Trash2, BookOpen, PlayCircle, Radio } from 'lucide-react'
import { cn } from '../utils'
import { useToast } from '../contexts/ToastContext'
import {
  getAsrStats, getPendingVoices, transcribeVoice, addBossRecording,
  getAsrTranscripts, transcriptToKnowledge, deleteAsrTranscript,
  type AsrStats, type AsrTranscript,
} from '../api'

type Tab = 'pending' | 'transcripts' | 'boss'

const inputCls =
  'bg-dark-700 border border-dark-600 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-accent-primary/60'
const btnPrimary =
  'px-3 py-1.5 bg-accent-primary text-dark-950 rounded-lg text-sm font-medium hover:bg-accent-primary/90 transition-colors flex items-center gap-1.5 disabled:opacity-50'
const btnGhost =
  'px-3 py-1.5 bg-dark-700 text-gray-300 rounded-lg text-sm hover:bg-dark-600 transition-colors flex items-center gap-1.5 disabled:opacity-50'

const errMsg = (e: any) =>
  e?.response?.data?.detail || e?.response?.data?.message || e?.message || '请求失败'

const fmtTime = (ts: number | null) => {
  if (!ts) return '-'
  const d = new Date(ts * (ts > 1e12 ? 1 : 1000))
  return d.toLocaleString('zh-CN', { hour12: false }).slice(0, 16)
}

export default function AsrView() {
  const { showToast } = useToast()
  const [tab, setTab] = useState<Tab>('pending')
  const [stats, setStats] = useState<AsrStats | null>(null)
  const [pending, setPending] = useState<{
    raw_chat_id: number; session_id: string; sender_name: string | null;
    voice_path: string | null; msg_server_id: number | null;
    timestamp: number | null; has_audio_file: boolean
  }[]>([])
  const [transcripts, setTranscripts] = useState<AsrTranscript[]>([])
  const [tTotal, setTTotal] = useState(0)
  const [tPage, setTPage] = useState(1)
  const [tFilter, setTFilter] = useState('')
  const [tSearch, setTSearch] = useState('')
  const [bossTitle, setBossTitle] = useState('')
  const [bossText, setBossText] = useState('')
  const [busyIds, setBusyIds] = useState<Set<number>>(new Set())

  const loadStats = useCallback(async () => {
    try {
      setStats(await getAsrStats())
    } catch (e: any) { showToast(errMsg(e), 'error') }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const loadPending = useCallback(async () => {
    try {
      const r = await getPendingVoices(50)
      setPending(r.items)
    } catch (e: any) { showToast(errMsg(e), 'error') }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const loadTranscripts = useCallback(async () => {
    try {
      const r = await getAsrTranscripts({
        source_type: tFilter || undefined, search: tSearch || undefined,
        page: tPage, page_size: 20,
      })
      setTranscripts(r.items); setTTotal(r.total)
    } catch (e: any) { showToast(errMsg(e), 'error') }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tFilter, tSearch, tPage])

  useEffect(() => {
    loadStats()
    loadPending()
  }, [loadStats, loadPending])
  useEffect(() => {
    if (tab === 'transcripts') loadTranscripts()
  }, [tab, loadTranscripts])

  const transcribe = async (rawChatId: number) => {
    setBusyIds((s) => new Set(s).add(rawChatId))
    try {
      const r = await transcribeVoice(rawChatId)
      showToast(r.existed ? '该语音此前已转写' : `转写完成：${r.text.slice(0, 30)}…`, 'success')
      loadPending(); loadStats()
    } catch (e: any) {
      showToast(errMsg(e), 'error')
    } finally {
      setBusyIds((s) => {
        const n = new Set(s); n.delete(rawChatId); return n
      })
    }
  }

  const transcribeAll = async () => {
    showToast(`开始批量转写 ${pending.length} 条语音`, 'success')
    for (const v of pending) {
      try {
        await transcribeVoice(v.raw_chat_id)
      } catch (e: any) {
        showToast(`#${v.raw_chat_id} 失败：${errMsg(e)}`, 'error')
        break
      }
    }
    loadPending(); loadStats()
  }

  const submitBoss = async () => {
    try {
      const t = await addBossRecording(bossTitle, bossText || undefined)
      showToast(`口播已入库：${t.text.slice(0, 40)}`, 'success')
      setBossTitle(''); setBossText('')
      loadStats()
      setTab('transcripts'); setTFilter('boss_recording')
    } catch (e: any) { showToast(errMsg(e), 'error') }
  }

  const toKb = async (t: AsrTranscript) => {
    try {
      const r = await transcriptToKnowledge(t.id)
      showToast(`已入知识提炼库（文章 #${r.article_id}）`, 'success')
      loadTranscripts(); loadStats()
    } catch (e: any) { showToast(errMsg(e), 'error') }
  }

  const remove = async (t: AsrTranscript) => {
    try {
      await deleteAsrTranscript(t.id)
      showToast('已删除转写记录', 'success')
      loadTranscripts(); loadStats()
    } catch (e: any) { showToast(errMsg(e), 'error') }
  }

  return (
    <div className="flex-1 flex flex-col h-full overflow-hidden bg-dark-950">
      <header className="h-16 px-6 flex items-center justify-between border-b border-dark-600 bg-dark-800/80 backdrop-blur-sm flex-shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-full bg-gradient-to-br from-rose-500 to-orange-500 flex items-center justify-center">
            <Mic size={20} className="text-white" />
          </div>
          <div>
            <h2 className="font-medium text-white">语音转写</h2>
            <p className="text-xs text-gray-500">微信语音 + 老板口播 → 文本 → 知识提炼库{stats ? `（引擎：${stats.engine}）` : ''}</p>
          </div>
        </div>
        <button onClick={() => { loadStats(); loadPending(); loadTranscripts() }} className={btnGhost}>
          <RefreshCw size={14} /> 刷新
        </button>
      </header>

      {stats && (
        <div className="px-6 py-3 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2 border-b border-dark-700 flex-shrink-0">
          {[
            { label: '语音消息总数', value: stats.voice_messages_total },
            { label: '待转写', value: stats.voice_messages_pending, warn: stats.voice_messages_pending > 0 },
            { label: '转写记录', value: stats.transcripts },
            { label: '老板口播', value: stats.boss_recordings },
            { label: '已入知识库', value: stats.pushed_to_kb },
          ].map((s) => (
            <div key={s.label} className="bg-dark-800 border border-dark-600 rounded-xl px-4 py-3">
              <p className="text-xs text-gray-500">{s.label}</p>
              <p className={cn('text-lg font-semibold mt-0.5', s.warn ? 'text-yellow-400' : 'text-white')}>{s.value}</p>
            </div>
          ))}
        </div>
      )}

      <div className="px-6 pt-3 flex gap-1 border-b border-dark-700 flex-shrink-0">
        {([
          { id: 'pending', name: '待转写语音' },
          { id: 'transcripts', name: '转写记录' },
          { id: 'boss', name: '老板口播' },
        ] as { id: Tab; name: string }[]).map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={cn(
              'px-4 py-2 text-sm rounded-t-lg transition-colors',
              tab === t.id
                ? 'bg-dark-800 text-white border border-dark-600 border-b-transparent -mb-px'
                : 'text-gray-400 hover:text-gray-200'
            )}
          >
            {t.name}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto px-6 py-4">
        {tab === 'pending' && (
          <div>
            <div className="flex items-center justify-between mb-3">
              <p className="text-sm text-gray-400">共 {pending.length} 条（最多显示 50 条，按时间倒序）</p>
              <button onClick={transcribeAll} disabled={pending.length === 0 || busyIds.size > 0} className={btnPrimary}>
                <PlayCircle size={14} /> 全部转写
              </button>
            </div>
            <div className="bg-dark-800 border border-dark-600 rounded-xl overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-gray-500 border-b border-dark-700">
                    <th className="px-3 py-2 font-medium">发送人</th>
                    <th className="px-3 py-2 font-medium">会话</th>
                    <th className="px-3 py-2 font-medium">语音文件</th>
                    <th className="px-3 py-2 font-medium">时间</th>
                    <th className="px-3 py-2 font-medium text-right">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {pending.map((v) => (
                    <tr key={v.raw_chat_id} className="border-b border-dark-700/50">
                      <td className="px-3 py-2 text-white">{v.sender_name || '-'}</td>
                      <td className="px-3 py-2 text-gray-500 font-mono text-xs max-w-[200px] truncate">{v.session_id}</td>
                      <td className="px-3 py-2">
                        <span className={cn('px-2 py-0.5 text-xs rounded-full', v.has_audio_file ? 'bg-green-500/10 text-green-400' : 'bg-gray-500/10 text-gray-400')}>
                          {v.has_audio_file ? '有音频引用' : '仅消息记录'}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-xs text-gray-500">{fmtTime(v.timestamp)}</td>
                      <td className="px-3 py-2 text-right">
                        <button
                          onClick={() => transcribe(v.raw_chat_id)}
                          disabled={busyIds.has(v.raw_chat_id)}
                          className={cn(btnGhost, 'px-2 py-1 text-xs ml-auto')}
                        >
                          <Mic size={12} /> {busyIds.has(v.raw_chat_id) ? '转写中…' : '转写'}
                        </button>
                      </td>
                    </tr>
                  ))}
                  {pending.length === 0 && (
                    <tr><td colSpan={5} className="px-3 py-10 text-center text-gray-500">没有待转写的语音消息</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === 'transcripts' && (
          <div>
            <div className="flex flex-wrap items-center gap-2 mb-3">
              <select value={tFilter} onChange={(e) => { setTFilter(e.target.value); setTPage(1) }} className={inputCls}>
                <option value="">全部来源</option>
                <option value="wechat_voice">微信语音</option>
                <option value="boss_recording">老板口播</option>
              </select>
              <input
                value={tSearch}
                onChange={(e) => { setTSearch(e.target.value); setTPage(1) }}
                placeholder="搜索转写文本"
                className={cn(inputCls, 'w-56')}
              />
              <span className="text-xs text-gray-500 ml-auto">共 {tTotal} 条</span>
            </div>
            <div className="space-y-2">
              {transcripts.map((t) => (
                <div key={t.id} className="bg-dark-800 border border-dark-600 rounded-xl p-4">
                  <div className="flex items-center gap-2 mb-1.5 text-xs">
                    <span className={cn(
                      'px-2 py-0.5 rounded-full',
                      t.source_type === 'boss_recording' ? 'bg-orange-500/10 text-orange-400' : 'bg-blue-500/10 text-blue-400'
                    )}>
                      {t.source_type === 'boss_recording' ? <><Radio size={10} className="inline mr-0.5" />老板口播</> : '微信语音'}
                    </span>
                    <span className="text-gray-400">{t.speaker || '-'}</span>
                    <span className="text-gray-600">· {t.engine || '-'} · {t.created_at ? t.created_at.slice(0, 16).replace('T', ' ') : '-'}</span>
                    {t.pushed_to_kb && <span className="px-2 py-0.5 rounded-full bg-green-500/10 text-green-400">已入知识库 #{t.kb_article_id}</span>}
                    <div className="flex-1" />
                    {!t.pushed_to_kb && t.engine?.startsWith('mock') && <span className="text-amber-300">模拟数据，仅演示</span>}
                    {!t.pushed_to_kb && t.engine?.startsWith('whisper') && <span className="text-sky-300">请到后台多模态库校对原件</span>}
                    {!t.pushed_to_kb && !/^(mock|whisper)/.test(t.engine || '') && (
                      <button onClick={() => toKb(t)} className={cn(btnGhost, 'px-2 py-1 text-xs')}>
                        <BookOpen size={12} /> 入知识库
                      </button>
                    )}
                    <button onClick={() => remove(t)} className="p-1.5 rounded-lg text-gray-500 hover:text-red-400 hover:bg-dark-600">
                      <Trash2 size={13} />
                    </button>
                  </div>
                  <p className="text-sm text-gray-200 whitespace-pre-wrap">{t.text}</p>
                </div>
              ))}
              {transcripts.length === 0 && <p className="text-gray-500 text-sm py-10 text-center">暂无转写记录</p>}
            </div>
            {tTotal > 20 && (
              <div className="flex items-center justify-end gap-2 mt-3 text-sm text-gray-400">
                <span className="text-xs">第 {tPage}/{Math.ceil(tTotal / 20)} 页</span>
                <button disabled={tPage <= 1} onClick={() => setTPage(tPage - 1)} className={cn(btnGhost, 'px-2 py-1 text-xs disabled:opacity-40')}>上一页</button>
                <button disabled={tPage >= Math.ceil(tTotal / 20)} onClick={() => setTPage(tPage + 1)} className={cn(btnGhost, 'px-2 py-1 text-xs disabled:opacity-40')}>下一页</button>
              </div>
            )}
          </div>
        )}

        {tab === 'boss' && (
          <div className="max-w-xl">
            <p className="text-sm text-gray-400 mb-4">
              请粘贴已审核的口播文本。留空生成的模拟内容仅供演示。
              录音文件请从后台多模态知识库导入。
            </p>
            <div className="space-y-3">
              <label className="block text-sm text-gray-400">标题
                <input className={cn(inputCls, 'mt-1 w-full')} value={bossTitle} onChange={(e) => setBossTitle(e.target.value)} placeholder="如：11月大促动员会" />
              </label>
              <label className="block text-sm text-gray-400">口播文本（选填，留空则 Mock 自动生成）
                <textarea rows={5} className={cn(inputCls, 'mt-1 w-full')} value={bossText} onChange={(e) => setBossText(e.target.value)} />
              </label>
              <button onClick={submitBoss} className={btnPrimary}>
                <Mic size={14} /> 入库
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
