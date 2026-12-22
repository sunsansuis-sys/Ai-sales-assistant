export const issueNames = {
  approved_conflict: '已通过但精评建议排除',
  partial_edit: '人工问答只填写了一侧',
  failed: '待审 · 精评失败',
  needs_review: '待审 · 建议复核或排除',
  unscored: '待审 · 尚未精评',
  reclassified: '已通过 · 人工调整分类',
}

export type Issue = keyof typeof issueNames
export type QualityFilter = { issue: Issue; from_ts: number; before_ts: number }
export const rateNames = {
  coverage: '清洗记录覆盖率',
  assessed: '成功精评覆盖率',
  failure: '精评失败率',
  approval: '审核通过率',
}

export interface Cohort {
  start: string
  end: string
  from_ts: number
  before_ts: number
  messages: {
    available: boolean; total: number; recorded: number; missing: number
    masked: number; filtered: number; outcomes: Record<string, number>
  }
  stages: {
    total: number; pending: number; approved: number; rejected: number; scored: number
    failed_assessments: number; high: number; unknown_tier: number; issues: Record<Issue, number>
  }
  rates: Record<keyof typeof rateNames, number | null>
}

export type QualityReport = { days: number; current: Cohort | null; previous: Cohort | null }

export function difference(current: number | null, previous?: number | null) {
  if (current == null || previous == null) return '暂无可比数据'
  const delta = Number(((current - previous) * 100).toFixed(1))
  return delta === 0 ? '与上期持平' : (delta > 0 ? '+' : '') + delta.toFixed(1) + ' 个百分点'
}

export function issueScope(cohort: Pick<Cohort, 'from_ts' | 'before_ts'>, issue: Issue): QualityFilter {
  return { issue, from_ts: cohort.from_ts, before_ts: cohort.before_ts }
}
