import MediaBaseline from './MediaBaseline'
import { useRef, useState } from 'react'
import api from '../api'
import MediaOriginal, { type Location, position } from './MediaOriginal'

interface Usage {
  configured: boolean
  estimated_cny: number
  unknown: number
  rows: { model: string; task: string; calls: number; outcome: string; retries: number;
    avg_ms: number; inputs?: number; outputs?: number; audio_ms?: number; cny: number; unknown: number }[]
}

interface Asset {
  id: string
  modality: 'voice' | 'image'
  raw_id?: number
  revision: number
  state: 'draft' | 'published'
  indexed: number
  engine: string
  count: number
  fields: Record<string, string[]>
}
interface Detail extends Asset {
  segments: (Location & { text: string; confidence?: number })[]
}
const path = '/admin/media'
const button = 'rounded px-3 py-1.5 bg-dark-500 hover:text-white disabled:opacity-40'
const label = (a: Asset) => [
  a.modality === 'image' ? '图片' : '语音', a.raw_id ? '消息 #' + a.raw_id : a.id.slice(0, 8),
  a.state === 'draft' ? '待审核' : a.indexed ? '已发布 · 向量 ' + a.indexed : '已发布 · 关键词',
].join(' · ')

export default function MediaPanel() {
  const input = useRef<HTMLInputElement>(null)
  const [route, setRoute] = useState('local')
  const [consent, setConsent] = useState(false)
  const [usage, setUsage] = useState<Usage>()
  async function refreshUsage() {
    setUsage((await api.get(path + '/usage')).data)
  }
  const [raw, setRaw] = useState('')
  const [voices, setVoices] = useState<{ id: number; timestamp: number }[]>([])
  const [page, setPage] = useState(1)
  const [list, setList] = useState<{ total: number; items: Asset[] }>({ total: 0, items: [] })
  const [asset, setAsset] = useState<Detail>()
  const [lines, setLines] = useState<string[]>([])
  const [focus, setFocus] = useState(0)
  const [vector, setVector] = useState(false)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  async function run(task: () => Promise<void>) {
    setMessage('')
    setBusy(true)
    try { await task() } catch (e) {
      const detail = (e as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
      setMessage(typeof detail === 'string' ? detail : '操作未确认，请刷新列表并检查输入或本地识别环境')
    } finally { setBusy(false) }
  }
  async function load(n: number) {
    const { data } = await api.get(path, { params: { page: n } })
    setList(data)
    setPage(n)
  }
  function select(a?: Detail) {
    setAsset(a)
    setFocus(0)
    setLines(a?.segments.map(s => s.text) || [])
    setVector(!!a?.indexed)
  }
  async function ingest() {
    const body = new FormData()
    const file = input.current?.files?.[0]
    if (file) body.append('file', file)
    if (raw) body.append('raw_id', raw)
    body.append('route', route)
    body.append('consent', String(consent))
    setConsent(false)
    const { data } = await api.post(path, body, { timeout: 300000 })
    setMessage(data.routing?.reused ? '已复用相同资料，未重新调用模型' : data.routing?.fallback
      ? '云端不可用，已降级至本地识别 · ' + data.routing.fallback : '识别完成 · ' + data.engine)
    select(data)
    setRaw('')
    if (input.current) input.current.value = ''
    await load(1)
    await refreshUsage()
  }
  async function change(action: 'publish' | 'withdraw' | 'delete') {
    if (!asset || (action === 'delete' && !confirm('永久删除库内原件、转写及索引？微信原消息将保留。'))) return
    const { data } = await api.post(path + '/' + asset.id, {
      revision: asset.revision, lines, action, vector,
    }, { timeout: 180000 })
    select(action === 'delete' ? undefined : data)
    await load(1)
    setMessage({ publish: '已更新问答索引', delete: '已删除资料', withdraw: '已撤回，未保存本次编辑' }[action])
  }
  const critical = lines.map((line,i) => /[¥￥元克斤天年月秒折]|小时|保修|承担|自理|型号|[A-Za-z]+[-_]?\d/.test(line)
    || (asset?.segments[i]?.confidence ?? 1) < .9)
  return <details className="mb-6 bg-dark-700 border border-dark-500 rounded-xl p-4 text-sm text-gray-300"
    onToggle={e => { if (e.target === e.currentTarget && e.currentTarget.open) void run(async () => {
      await load(1)
      await refreshUsage()
      setVoices((await api.get(path + '/voices')).data)
    }) }}>
    <summary className="cursor-pointer font-medium text-white">多模态知识库 · 图片与微信语音</summary>
    <fieldset disabled={busy} className="mt-4 min-w-0 space-y-3">
      <p className="text-xs text-amber-200">仅导入已获授权的资料。原件未经脱敏保存在数据库，识别后须人工校对。发布文字可被问答及已配置的外部模型使用。</p>
      <div className="space-y-2">
        <select value={route} className="p-2 rounded bg-dark-800" onChange={e => { setRoute(e.target.value); setConsent(false) }}>
          <option value="local">仅本地识别</option>
          <option value="auto">自动 · Qwen OCR / ASR，失败转本地</option>
          <option value="vision">商品外观分析 · Qwen VL（仅图片）</option>
        </select>
        {route !== 'local' && <label className="block text-xs text-amber-200">
          <input type="checkbox" checked={consent} onChange={e => setConsent(e.target.checked)} /> 授权本次将未脱敏画面或录音发送至百炼，可能产生费用。云端结果可能没有精确行框或分段时间。
        </label>}
      </div>
      <input onChange={() => setConsent(false)} ref={input} type="file" className="max-w-full text-xs" accept="image/png,image/jpeg,image/webp,audio/*,.silk,.m4a" />
      <div className="flex flex-wrap gap-2">
        <input type="number" min={1} list="media-voices" placeholder="微信消息 ID（可选）" value={raw}
          onChange={e => { setRaw(e.target.value); setConsent(false) }} className="bg-dark-800 p-2 rounded" />
        <datalist id="media-voices">{voices.map(v => <option key={v.id} value={v.id}>{new Date(v.timestamp*1000).toLocaleString()}</option>)}</datalist>
        <button disabled={route !== 'local' && !consent} className={button} onClick={() => run(ingest)}>开始识别</button>
      </div>
      <p className="text-xs">单文件 ≤ 12 MB，录音 ≤ 180 秒。只填语音消息 ID 可读取本地 Voice 文件。图片请上传解密后的原图。</p>
      <div className="flex flex-wrap gap-2 items-center">
        <select value={asset && list.items.some(a => a.id === asset.id) ? asset.id : ''} className="bg-dark-800 p-2 rounded max-w-full"
          onChange={e => { const id = e.target.value; void run(async () => select(id ? (await api.get(path + '/' + id)).data : undefined)) }}>
          <option value="">选择资料 · 共 {list.total} 份</option>
          {list.items.map(a => <option key={a.id} value={a.id}>{label(a)} · {a.fields.models.join(' ')}</option>)}
        </select>
        <button className={button} disabled={page <= 1} onClick={() => run(() => load(page-1))}>上一页</button>
        <button className={button} disabled={page*10 >= list.total} onClick={() => run(() => load(page+1))}>下一页</button>
        <button className={button} onClick={() => run(async () => { await load(page); select() })}>刷新列表</button>
      </div>
      {asset && <>
        <p>{label(asset)} · {asset.engine} · v{asset.revision}</p>
        <div className="flex gap-2 flex-wrap text-xs">
          {Object.values(asset.fields).flat().map((v,i) => <span key={i} className="rounded bg-sky-900 px-2 py-1">{v}</span>)}
        </div>
        <MediaOriginal key={asset.id} id={asset.id} image={asset.modality === 'image'} location={asset.segments[focus]} />
        <p className="text-xs">点击文字定位原件。清空可排除该段，发布时重新提取字段并替换旧索引。</p>
        {critical.some(Boolean) && <p className="text-xs text-amber-200">
          建议对照原件复核 {critical.filter(Boolean).length} 段，尤其是型号、金额、单位、责任方和低置信度文字。
        </p>}
        <div className="max-h-72 overflow-auto space-y-2">
          {asset.segments.map((s,i) => <label key={i} className="block text-xs">
            {critical[i] && <span className="text-amber-300 mr-2">重点复核</span>}
            {position(s,i+1)} {s.confidence != null && ' · OCR 置信度 ' + (100*s.confidence).toFixed(1) + '%'}
            <textarea rows={2} value={lines[i]} onFocus={() => setFocus(i)} onChange={e =>
              setLines(lines.map((line,j) => i === j ? e.target.value : line))}
              className="mt-1 block w-full bg-dark-800 p-2 rounded text-sm focus:ring-1 ring-sky-400" />
          </label>)}
        </div>
        <label className="block text-xs"><input type="checkbox" checked={vector} onChange={e => setVector(e.target.checked)} /> 同步向量索引（向已配置的嵌入服务发送脱敏文字，取消勾选仅保留关键词索引）</label>
        <div className="flex flex-wrap gap-2">
          <button className={button + ' text-emerald-300'} onClick={() => run(() => change('publish'))}>审核并发布</button>
          {asset.state === 'published' && <button className={button} onClick={() => run(() => change('withdraw'))}>撤回</button>}
          <button className={button + ' text-red-300'} onClick={() => run(() => change('delete'))}>删除资料</button>
        </div>
      </>}
      <div className="border-t border-dark-500 pt-3 text-xs space-y-2">
        <button className={button} onClick={() => run(refreshUsage)}>刷新调用统计</button>
        {usage && <>
          <span className="ml-2">{usage.configured ? '已配置百炼密钥' : '未配置百炼密钥'} · 累计已估算 ¥{usage.estimated_cny.toFixed(6)} · {usage.unknown} 次费用未知</span>
          <p>仅统计多模态识别和决策请求，含重试。金额按配置单价估算，以服务商账单为准。</p>
          {!!usage.rows.length && <div className="overflow-auto"><table className="w-full whitespace-nowrap text-left">
            <thead><tr>{['模型 / 状态','调用 / 重试','输入 / 输出 Token','音频秒','平均耗时','估算金额'].map(h => <th className="pr-4" key={h}>{h}</th>)}</tr></thead>
            <tbody>{usage.rows.map(r => <tr key={r.task + r.model + r.outcome}>
              <td className="pr-4 py-1">{r.model} · {r.outcome}</td><td>{r.calls} / {r.retries}</td>
              <td>{r.inputs ?? '—'} / {r.outputs ?? '—'}</td><td>{r.audio_ms ? r.audio_ms/1000 : '—'}</td>
              <td>{Math.round(r.avg_ms)} ms</td><td>{r.unknown === r.calls ? '未知' : '¥' + r.cny.toFixed(6)}</td>
            </tr>)}</tbody>
          </table></div>}
        </>}
      </div>
    </fieldset>
    <MediaBaseline />
    <p role="status" className="mt-2 text-amber-200">{busy ? '处理中，请稍候…' : message}</p>
  </details>
}
