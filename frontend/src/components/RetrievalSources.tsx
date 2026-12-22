import MediaOriginal, { type MediaRef, position } from './MediaOriginal'
import { useAuth } from '../contexts/AuthContext'
import { ExternalLink } from 'lucide-react'

export interface ToolTrace {
  mode: 'tools'
  elapsed_ms: number
  tool: { name?: string, status: 'verified' | 'clarify' | 'unavailable', model_echo?: boolean }
}

export interface RetrievalTrace {
  standard?: boolean
  mode: 'bm25' | 'vector' | 'hybrid'
  inherited_model?: string
  model_distance?: number
  rewrite_terms?: string[]
  ambiguous_model?: boolean
  audit?: { status: string; cited: number[]; model?: string; decision?: string; fallback?: string; supplemented?: boolean; coverage?: {topic: string; cited: number[]}[] }
  bm25_hits: number
  vector_hits: number
  fused: number
  eligible: number
  reranker: 'off' | 'local' | 'model'
  warnings: string[]
  elapsed_ms: number
}

export interface KnowledgeSource {
  media?: MediaRef
  type?: string
  id: number
  session_id: string | null
  summary: string
  source_ids?: number[]
  source?: string
  verified?: boolean
  truncated?: boolean
  similarity: number | null
  bm25_score?: number | null
  bm25_rank?: number | null
  vector_rank?: number | null
  fusion_rank?: number
  rrf_score?: number
  rerank_score?: number | null
  preview?: string
}

const auditLabels: Record<string, string> = {
  paraphrased: '已根据资料改写并核对引用',
  guided: '已引导补充条件，未作业务承诺',
  local_rewrite: '根据本地证据整理',
  offer_unconfirmed: '未核实当前活动，已引导确认商品和优惠条件',
  standard: '已引用发布的标准答案',
  general: '通用售后指引，未引用店铺政策',
  matched: '引用与资料原句匹配', extract: '展示本地证据原句', model_abstained: '模型建议进一步核实',
  unsupported: '回复与证据不符，已拦截', invalid_citation: '来源编号无效或不相关，已拦截',
  missing_citation: '缺少引用，已拦截', insufficient: '未找到可核实的完整陈述',
  conflict: '资料有冲突，需人工确认', empty: '没有可用来源', ambiguous: '需明确商品型号',
}

const recoveryLabels: Record<string, string> = {
  unverified_draft: '模型改写未通过核验，已使用明确的本地资料',
  length: '模型生成被截断', overloaded: '模型繁忙', provider_error: '模型服务异常', empty_generation: '模型未返回正文',
}

const warnings: Record<string, string> = {
  unsafe_source: '已跳过疑似含指令或不安全内容的来源',
  embedding_unavailable: '向量服务不可用，本次未使用向量召回',
  invalid_vectors: '已跳过空值、损坏或维度不符的向量',
  article_vector_unavailable: '知识条目向量检索不可用',
  chunk_vector_unavailable: '对话向量检索不可用',
  reranker_unavailable: '模型精排不可用，已采用本地精排',
}

export default function RetrievalSources({ sources, trace, onJumpToMessage }: {
  sources: KnowledgeSource[]
  trace?: RetrievalTrace | ToolTrace
  onJumpToMessage?: (sid: string, mid?: number) => void
}) {
  const { user } = useAuth()
  const mode = { hybrid: '混合检索', bm25: '关键词检索', vector: '向量检索' }
  if (trace?.mode === 'tools') {
    const tool = trace.tool
    const labels: Record<string,string> = {
      order_total: '订单实付', compare_prices: '含邮比价', delivery_date: '日期推算',
      fit_length: '尺寸适配', convert_length: '单位换算',
    }
    const title = tool.status === 'verified' ? (labels[tool.name || ''] || '销售计算') + ' · 已按输入计算'
      : tool.status === 'clarify' ? '请补充计算条件' : '工具未执行'
    return <p className="mt-2 text-xs text-gray-400">{title} · {Math.round(trace.elapsed_ms)} ms</p>
  }
  const reranker = { off: '未精排', local: '本地精排', model: '模型精排' }
  return (
    <div className="mt-2 space-y-2 text-left text-xs text-gray-400">
      {trace && (
        <>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <strong className="text-gray-300">{trace.standard ? '标准问法匹配' : mode[trace.mode]}</strong>
            {trace.rewrite_terms?.length ? <span>补充检索词 · {trace.rewrite_terms.join(' / ')}</span>
              : trace.inherited_model && <span>沿用型号 {trace.inherited_model}</span>}
            {trace.model_distance && <span>型号来自前 {trace.model_distance} 轮</span>}
            {!trace.standard && <span>关键词 {trace.bm25_hits} · 向量 {trace.vector_hits}</span>}
            {!trace.standard && <span>融合 {trace.fused} · {reranker[trace.reranker]}</span>}
            <span>{Math.round(trace.elapsed_ms)} ms</span>
          </div>
          {trace.audit && <p className={['matched','extract','standard','paraphrased'].includes(trace.audit.status) ? 'text-emerald-300' : 'text-amber-300'}>
            {trace.audit.supplemented && '已补充缺失证据 · '}
            {auditLabels[trace.audit.status] || '待核实'}
          </p>}
          {trace.audit?.coverage?.map(item => <p key={item.topic}>
            {item.topic} · {item.cited.length ? item.cited.map(n => '[来源 ' + n + ']').join(' ') : '仍需核实'}
          </p>)}
          {trace.audit?.model && <p>决策 · {trace.audit.model === 'local' ? '本地证据校验' : trace.audit.model}
            {trace.audit.decision === 'human' ? ' · 建议转人工' : trace.audit.decision === 'clarify' ? ' · 请补充信息' : ''}
            {trace.audit.fallback && ' · ' + (recoveryLabels[trace.audit.fallback] || trace.audit.fallback)}
          </p>}
          {trace.ambiguous_model && !trace.audit && <p className="text-amber-300">涉及多个型号，请明确商品。</p>}
          {trace.warnings.map(w => <p key={w} className="text-amber-300">{warnings[w] || w}</p>)}
        </>
      )}
      {sources.map((s, i) => (
        <details key={(s.type || 'source') + s.id} className="rounded-lg border border-dark-500 bg-dark-700/70">
          <summary className="cursor-pointer px-3 py-2 leading-relaxed break-words hover:text-white">
            <span className="text-sky-300 mr-2">[来源 {i + 1}]</span>
            {trace?.audit?.cited.includes(i+1) && <span className="mr-2 text-emerald-300">已引用</span>}
            {s.media ? (s.media.modality === 'image' ? '图片 OCR' : '语音 ASR') : s.type === 'standard' ? '标准业务知识' : s.type === 'article' ? '知识条目' : '对话片段'}
            {(s.verified || s.source === 'labeled') && <span className="ml-1 text-emerald-300">{s.verified ? '已验证' : '标注来源'}</span>}
            <span className="ml-2 text-gray-200">{s.summary?.slice(0, 65) || '查看详情'}</span>
          </summary>
          <div className="px-3 pb-3 space-y-2">
            {s.media && <div className="break-all">
              {position(s.media, s.media.segment)} · v{s.media.revision} · {s.media.asset_id}
              {user?.role === 'admin' && <MediaOriginal key={s.media.asset_id} id={s.media.asset_id}
                image={s.media.modality === 'image'} location={s.media} />}
            </div>}
            {s.preview && <p className="whitespace-pre-wrap break-words leading-relaxed text-gray-200">{s.preview}</p>}
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {(s.type === 'chunk' || s.type === 'article') && <code title="评测集来源编号">{s.type}:{s.id}</code>}
              {s.bm25_rank != null && <span>BM25 第 {s.bm25_rank} 名 · {s.bm25_score?.toFixed(3)}</span>}
              {s.similarity != null && <span>向量{s.vector_rank ? '第 ' + s.vector_rank + ' 名' : ''} · {s.similarity.toFixed(3)}</span>}
              {s.rrf_score != null && <span>RRF 第 {s.fusion_rank} 名 · {s.rrf_score.toFixed(5)}</span>}
              {s.rerank_score != null && <span>精排分 {s.rerank_score.toFixed(3)}</span>}
              {s.truncated && <span>仅引用部分内容</span>}
            </div>
            {onJumpToMessage && s.session_id && (
              <button type="button" className="inline-flex items-center gap-1 text-accent-primary"
                onClick={() => s.session_id && onJumpToMessage(s.session_id, s.source_ids?.[0])}>
                <ExternalLink size={12} /> 查看原会话
              </button>
            )}
          </div>
        </details>
      ))}
    </div>
  )
}
