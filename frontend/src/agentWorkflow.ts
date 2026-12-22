export const actions: Record<string,string> = {
  order_total: '订单实付', budget: '核对预算', compare_orders: '比较两单实付',
  compare_prices: '含邮比价', delivery_date: '推算日期', convert_length: '换算长度',
  fit_length: '核对尺寸', knowledge: '知识库问答', clarify: '确认需求', unsupported: '超出权限',
}
export const states: Record<string,string> = {
  ready: '可执行', running: '执行中', waiting: '需要处理', completed: '全部完成', stopped: '无法继续',
  partial: '部分完成', pending: '待执行', blocked: '等待前置结果', done: '已完成', failed: '执行失败',
  clarify: '需补充', rejected: '已拒绝', cancelled: '已取消',
}

export function summary(steps: {kind:string; state:string; answer:string}[]) {
  return steps.map((step,i) => {
    const label = (i+1) + '. ' + actions[step.kind]
    if (step.state === 'done') return label + ' · ' + step.answer
    return label + ' · ' + states[step.state]
  }).join('\n')
}

export function canRetry(state:string, attempts:number, max:number, stage:string) {
  return ['ready','waiting'].includes(stage) && ['failed','clarify'].includes(state) && attempts < max
}
