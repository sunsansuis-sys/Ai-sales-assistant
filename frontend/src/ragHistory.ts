interface Turn {
  role: string
  content: string
  calculation?: boolean
  retrieval?: { mode: string }
  origin?: number
}

export function priorQuestions(messages: Turn[], before = messages.length) {
  const result: string[] = []
  for (let i = before - 1; i >= 0 && result.length < 6; i--) {
    const m = messages[i]
    if (m.role !== 'user' || !m.content.trim() || m.content.startsWith('[优化反馈]') ||
        m.calculation || messages[i+1]?.retrieval?.mode === 'tools') continue
    result.unshift(m.content.slice(0, 2000))
  }
  return result
}

export function originalTurn(messages: Turn[], index: number) {
  const origin = messages[index]?.origin
  if (origin != null && origin >= 0 && origin < index && messages[origin]?.role === 'user') return origin
  for (let i = index - 1; i >= 0; i--) {
    if (messages[i].role === 'user' && !messages[i].content.startsWith('[优化反馈]')) return i
  }
  return -1
}
