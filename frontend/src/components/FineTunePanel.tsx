import { useState } from 'react'
import api from '../api'

const modes = { base: '基座', base_rag: '基座 + 检索', adapter: '微调', adapter_rag: '微调 + 检索' }
const groupNames: Record<string, string> = {
  '0': '基座', '100-repeat': '100 条重复三次',
  '100-matched': '100 条轮数匹配', '100-matched-repeat': '100 条轮数匹配并重复三次',
}
type Scores = Record<keyof typeof modes, { char_f1?: number, exact?: number, generated_ms?: number }>
type Report = {
  available: boolean
  configured: string | null
  judges?: {
    suite: string, qualified: boolean, count: number, controls: number, review_count: number,
    sensitivity: number, specificity: number, stability: number,
    groups: { group: string, count: number, score: number, stable: number, needs_review: number }[]
  }[]
  blind?: {
    version: string, count: number, pairs: number,
    primary: { delta: number, lower: number, upper: number },
    groups: { group: string, size: number, hard: number, steps: number, eval_loss: number, preference: number, paired: number }[]
  }[]
  provenance?: { checked_at: string, messages: number, demo_messages: number, approved: number, pending: number, eligible: number }
  supplements?: { name: string, examples: number, pairs: number, rules: number }[]
  scales?: {
    suite: string, count: number, pairs: number, families: number,
    samples: { group: string, seed: number, steps: number, eval_loss: number,
      preference: number, paired: number, delta: number, lower: number, upper: number }[]
  }[]
  datasets: { name: string, synthetic: boolean, train: number, validation: number, test: number }[]
  runs: {
    name: string, dataset: string, ready: boolean, smoke: boolean,
    metrics: { train_loss?: number, eval_loss?: number, peak_reserved_mib?: number, elapsed_seconds?: number },
    evaluation: { count: number, skipped: number, scores: Scores } | null
  }[]
}

export default function FineTunePanel() {
  const [report, setReport] = useState<Report>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  async function load() {
    setBusy(true)
    setError(false)
    try {
      setReport((await api.get<Report>('/admin/finetune')).data)
    } catch {
      setError(true)
    } finally {
      setBusy(false)
    }
  }
  return (
    <details className="rounded-lg bg-dark-700 mb-6 p-5 text-gray-300 text-sm"
      onToggle={e => { if (e.currentTarget.open && !report && !busy) load() }}>
      <summary className="font-semibold cursor-pointer text-base text-gray-100">
        本地微调实验 <span className="text-xs ml-3 font-normal text-gray-400">Qwen2.5-3B · QLoRA 4bit</span>
      </summary>
      <div className="mt-4 flex flex-wrap gap-3 items-center">
        <span>问答生成配置 · {report?.configured || '默认服务'}</span>
        <button className="ml-auto text-sky-300" onClick={load} disabled={busy}>{busy ? '读取中…' : '刷新实验记录'}</button>
      </div>
      {error && <p role="alert" className="text-amber-300">无法读取微调记录，请检查后台服务和管理员权限。</p>}
      {report && !report.available && <p className="mt-2 text-amber-300">当前后端未挂载 D 盘本地训练目录。</p>}
      {report?.available && (
        <div className="space-y-4 mt-4">
          {report.provenance && (
            <section className="bg-dark-800 rounded-lg p-4">
              <h3 className="font-semibold text-white">业务库来源核查</h3>
              <p className="text-xs mt-1 text-gray-400">最近一次只读核查 · {new Date(report.provenance.checked_at).toLocaleString()}</p>
              <p className="mt-2">消息 {report.provenance.messages} 条，其中演示消息 {report.provenance.demo_messages} 条。已通过 {report.provenance.approved} 段对话，待审核 {report.provenance.pending} 段。</p>
              <p className={report.provenance.eligible ? 'text-emerald-300' : 'text-amber-300'}>
                符合训练条件的对话 {report.provenance.eligible} 段。演示数据和未逐条授权的对话会被排除。
              </p>
            </section>
          )}
          {report.supplements?.map(s => (
            <p className="bg-dark-800 rounded-lg p-4" key={s.name}>
              {s.name} · 合成困难样本 {s.examples} 条，{s.pairs} 对条件变化，覆盖 {s.rules} 条判断规则。仅用于训练补充。
            </p>
          ))}
          {report.judges?.map(j => (
            <section key={j.suite} className="rounded-lg bg-dark-800 p-4">
              <h3 className="font-semibold text-white">生成回复自动评审 · {j.suite} · Qwen 裁判 v3</h3>
              <p className="mt-2">共 {j.count} 条合成场景回复，三项判断均稳定 {(j.stability*100).toFixed(1)}%，待人工复核 {j.review_count} 条。</p>
              <p className="mt-1 text-xs text-gray-400">{j.controls} 条对照中，正确答案稳定通过 {(j.sensitivity*100).toFixed(1)}%，相反答案稳定拒绝 {(j.specificity*100).toFixed(1)}%。</p>
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-right tabular-nums whitespace-nowrap">
                  <thead className="text-xs text-gray-400"><tr>
                    <th className="text-left">组别</th><th>回复数</th><th>加权分</th><th>判断稳定</th><th>待复核</th>
                  </tr></thead>
                  <tbody>{j.groups.map(g => (
                    <tr key={g.group} className="border-t border-dark-500">
                      <th className="text-left py-2">{g.group}</th><td>{g.count}</td><td>{g.score.toFixed(1)}</td>
                      <td>{(100*g.stable).toFixed(1)}%</td><td>{(100*g.needs_review).toFixed(1)}%</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              <p className="mt-2 text-xs text-amber-300">{!j.qualified && '对照检查未通过，全部回复需复核。'}
                裁判与被评模型同源。分数按事实、依据与安全、问题解决加权，仅供排查。任一项否决、换序不稳定或回复截断均需复核。
              </p>
            </section>
          ))}
          {report.blind?.map(b => (
            <section key={b.version} className="rounded-lg bg-dark-800 p-4">
              <h3 className="font-semibold text-white">困难样本增强盲测 · {b.version}</h3>
              <p className="mt-1 text-xs text-gray-400">{b.count} 道合成题，共 {b.pairs} 对相反条件。A 为基座，B 至 E 展示两次训练的均值。</p>
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-right whitespace-nowrap tabular-nums">
                  <thead className="text-xs text-gray-400"><tr>
                    <th className="text-left">组别</th><th>普通样本</th><th>困难样本</th><th>更新步数</th>
                    <th>验证损失</th><th>候选偏好率</th><th>两侧全对率</th>
                  </tr></thead>
                  <tbody>{b.groups.map(g => (
                    <tr key={g.group} className={`border-t border-dark-500 ${['C','D'].includes(g.group) ? 'text-sky-200' : ''}`}>
                      <th className="text-left py-2">{g.group}</th><td>{g.size-g.hard}</td><td>{g.hard}</td><td>{g.steps}</td>
                      <td>{g.eval_loss.toFixed(3)}</td><td>{(100*g.preference).toFixed(2)}%</td><td>{(100*g.paired).toFixed(2)}%</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
              <p className="mt-3 text-sm">同等条数下，C 组相对 D 组的候选偏好率变化为 {(100*b.primary.delta).toFixed(2)} 个百分点，95% 区间为 [{(100*b.primary.lower).toFixed(2)}, {(100*b.primary.upper).toFixed(2)}]。</p>
              <p className="mt-1 text-xs text-gray-400">
                {b.primary.lower <= 0 && b.primary.upper >= 0 && '区间包含零，尚不能确认稳定差异。'}
                偏好率比较两个候选答案的相对概率，两侧全对要求条件互换后也能选对。实际生成质量需另行审核。
              </p>
            </section>
          ))}
          {report.scales?.map(scale => (
            <section key={scale.suite} className="rounded-lg bg-dark-800 p-4">
              <h3 className="font-semibold text-white">{scale.suite} · 合成数据规模对照</h3>
              <p className="mt-2 text-xs text-gray-400">
                {scale.count} 题，{scale.pairs} 对相反条件。偏好率衡量模型更倾向于正确候选回答的比例，两侧全对要求条件改变后也答对。
                区间按 {scale.families} 个题族重采样。此结果不能直接推断真实销售效果。
              </p>
              <div className="overflow-x-auto mt-3">
                <table className="w-full text-right tabular-nums whitespace-nowrap">
                  <thead className="text-xs text-gray-400"><tr>
                    <th className="text-left">训练条数</th><th>种子</th><th>更新步数</th><th>验证损失</th>
                    <th>偏好率</th><th>两侧全对</th><th>较基座变化与 95% 区间（百分点）</th>
                  </tr></thead>
                  <tbody>{scale.samples.map(x => (
                    <tr className="border-t border-dark-500" key={x.seed + '-' + x.group}>
                      <td className="text-left py-2">{groupNames[x.group] ?? x.group}</td>
                      <td>{x.seed}</td><td>{x.steps}</td><td>{x.eval_loss.toFixed(3)}</td>
                      <td>{(100*x.preference).toFixed(1)}%</td><td>{(100*x.paired).toFixed(1)}%</td>
                      <td>{x.group === '0' ? '—' : `${(100*x.delta).toFixed(1)} [${(100*x.lower).toFixed(1)}, ${(100*x.upper).toFixed(1)}]`}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </section>
          ))}
          <div className="flex flex-wrap gap-3">
            {report.datasets.map(d => (
              <div key={d.name} className="rounded-lg bg-dark-800 p-3">
                <span className="font-semibold text-white">{d.name}</span>
                <span className={d.synthetic ? 'text-amber-300 ml-3' : 'text-sky-300 ml-3'}>{d.synthetic ? '合成演示' : '已审核数据'}</span>
                <div className="mt-1 tabular-nums">训练 {d.train}　验证 {d.validation}　测试 {d.test}</div>
              </div>
            ))}
          </div>
          {!report.runs.length && <p>暂无训练记录。请在本机通过 finetune/run.ps1 准备数据并启动训练。</p>}
          {report.runs.map(run => (
            <div className="rounded-lg border border-dark-500 p-4" key={run.name}>
              <div className="flex flex-wrap gap-3 items-center">
                <strong className="text-white">{run.name}</strong><span>数据集 {run.dataset}</span>
                <span className={run.ready ? 'text-emerald-300' : 'text-gray-400'}>
                  {run.ready ? (run.smoke ? '试跑通过' : '适配器已保存') : '尚未生成适配器'}
                </span>
              </div>
              {run.ready && <div className="flex flex-wrap gap-4 text-xs text-gray-400 mt-2">
                <span>训练损失 {run.metrics.train_loss?.toFixed(4)}</span>
                <span>验证损失 {run.metrics.eval_loss?.toFixed(4)}</span>
                <span>峰值预留显存 {run.metrics.peak_reserved_mib} MiB</span>
                <span>耗时 {run.metrics.elapsed_seconds?.toFixed(1)} 秒</span>
              </div>}
              {run.evaluation && <div className="mt-4 overflow-x-auto">
                <table className="w-full whitespace-nowrap text-right tabular-nums">
                  <thead className="text-xs text-gray-400"><tr>
                    <th className="text-left">测试 {run.evaluation.count} 题 · 跳过 {run.evaluation.skipped} 题</th>
                    <th className="pl-4">字符 F1</th><th className="pl-4">完全匹配率</th><th className="pl-4">平均生成 ms</th>
                  </tr></thead>
                  <tbody>{(Object.keys(modes) as (keyof Scores)[]).map(k => {
                    const cell = run.evaluation!.scores[k]
                    return <tr key={k} className="border-b border-dark-500">
                      <td className="py-2 text-left">{modes[k]}</td>
                      <td>{cell.char_f1?.toFixed(4)}</td><td>{cell.exact?.toFixed(4)}</td><td>{cell.generated_ms?.toFixed(0)}</td>
                    </tr>
                  })}</tbody>
                </table>
              </div>}
            </div>
          ))}
          <p className="text-xs text-gray-400">检索实验只从训练集查找相似问答。字符 F1 衡量回答与参考文本的字面重合度，事实准确性仍需人工核实。</p>
        </div>
      )}
    </details>
  )
}
