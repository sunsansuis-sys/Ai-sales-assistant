export const strategies = ['bm25', 'vector', 'hybrid', 'rerank'] as const
type Strategy = typeof strategies[number]
export const names = { bm25: 'BM25', vector: '向量', hybrid: '混合 RRF', rerank: '混合 + 精排' }

export const columns = ['hit', 'recall', 'precision', 'mrr', 'ndcg', 'empty', 'p50_ms', 'p95_ms'] as const
type Row = Record<typeof columns[number], number | null> & { positive: number, negative: number, issues: number }
type Summary = Record<Strategy, Row>
type Run = {
  ranking: string[], scores: { ndcg?: number, empty?: number }, warnings: string[],
  bm25_hits: number, vector_hits: number, eligible: number, retrieval_ms: number
}
export interface EvalCase {
  id: string, query?: string, group: string, relevant: Record<string, number>, runs: Record<Strategy, Run>
}
export interface Report {
  schema_version: number, demo: boolean, k: number, count: number, documents: number, vectors: number,
  dataset_sha256: string, corpus_sha256: string, parameters: { embedding: string, reranker: string },
  summary: Summary, groups: Record<string, Summary>, cases: EvalCase[],
  comparisons: { baseline: Strategy, target: Strategy, delta: number, ci: number[] | null,
    wins: number, ties: number, losses: number }[]
}

const strings = (v: unknown) => Array.isArray(v) && v.every(s => typeof s === 'string')
const validSummary = (s: Summary) => strategies.every(key => {
  const row = s[key]
  return [row.positive, row.negative, row.issues].every(Number.isInteger)
    && columns.every(col => row[col] === null || Number.isFinite(row[col]))
})

// 在本地检查导入报告的结构，文件不会上传到服务器。
export function parseReport(value: unknown): Report {
  const r = value as Report
  if (r.schema_version !== 1 || typeof r.demo !== 'boolean'
    || ![r.k, r.count, r.documents, r.vectors].every(Number.isInteger) || r.k < 1 || r.k > 20
    || !strings([r.parameters.embedding, r.parameters.reranker, r.dataset_sha256, r.corpus_sha256])
    || !validSummary(r.summary) || !Object.values(r.groups).every(validSummary)
    || !r.comparisons.every(p => strategies.includes(p.baseline) && strategies.includes(p.target)
      && [p.delta, p.wins, p.ties, p.losses].every(Number.isFinite)
      && (p.ci === null || (Array.isArray(p.ci) && p.ci.length === 2 && p.ci.every(Number.isFinite))))
    || !r.cases.length || r.count !== r.cases.length || !r.cases.every(c =>
      strings([c.id, c.group, c.query ?? '']) && Object.prototype.hasOwnProperty.call(r.groups, c.group)
      && Object.values(c.relevant).every(Number.isInteger)
      && strategies.every(s => {
        const run = c.runs[s]
        return strings(run.ranking) && strings(run.warnings)
          && [run.bm25_hits, run.vector_hits, run.eligible, run.retrieval_ms].every(Number.isFinite)
          && Number.isFinite(Object.keys(c.relevant).length ? run.scores.ndcg : run.scores.empty)
      }))) throw new Error('无效的检索报告')
  return r
}

export function outcome(c: EvalCase) {
  if (strategies.some(s => c.runs[s].warnings.length)) return '降级'
  const { hybrid, rerank } = c.runs
  if (!Object.keys(c.relevant).length) return rerank.scores.empty ? '正确空召回' : '负例误召回'
  const diff = rerank.scores.ndcg! - hybrid.scores.ndcg!
  if (diff < 0) return '精排退步'
  if (diff > 0) return '精排提升'
  return rerank.scores.ndcg ? '持平' : '混合与精排均未命中'
}
