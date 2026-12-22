import { useEffect, useState } from 'react'
import { BookOpen, CheckCircle2, FileText, Plus, RefreshCw, Search, Trash2 } from 'lucide-react'
import { isAxiosError } from 'axios'
import api from '../api'
import { cn } from '../utils'
import { useToast } from '../contexts/ToastContext'

type Entry = { title: string; answer: string; aliases: string[]; category: string }
type Row = { id: number; updated: string; revision: number; draft: Entry; live: Entry | null }
const categories = ['商品介绍', '退款流程', '退换条件', '运费规则', '发货物流', '优惠活动', '销售话术', '常见问题']
const empty: Entry = { title: '', answer: '', aliases: [], category: '常见问题' }
const templates: Entry[] = [
  { title: '退款流程是什么？', category: '退款流程', aliases: ['怎么申请退款', '如何办理退款', '退款流程'],
    answer: '在购买平台打开「我的订单」，选择需要退款的商品，点击「申请售后」。\n按页面提示选择仅退款或退货退款，填写原因并提交凭证。\n如需退货，请确认寄回地址后再寄出，保留物流凭证。在售后详情中查看进度。' },
  { title: '退货的运费谁承担？', category: '运费规则', aliases: ['退货运费谁付', '退货邮费谁出', '退货运费谁承担'],
    answer: '请先查看订单售后页面的运费险和退货服务。商品有质量问题或发错货时，请保留图片等凭证，联系商家确认运费承担方式后再寄出。' },
  { title: '发货后怎么查物流？', category: '发货物流', aliases: ['在哪里查看物流', '怎么查快递'],
    answer: '在购买平台进入「我的订单」，打开对应订单，选择「查看物流」。若已发货但长时间没有更新，请通过订单页联系在线客服核实。' },
]
const path = '/admin/standards'
const same = (a: Entry, b: Entry) => a.title === b.title && a.category === b.category &&
  a.answer === b.answer && JSON.stringify(a.aliases) === JSON.stringify(b.aliases)
const status = (r: Row) => !r.live ? '草稿' : same(r.draft, r.live) ? '已发布' : '待更新'

export default function StandardsPanel() {
  const [rows, setRows] = useState<Row[]>([])
  const [selected, setSelected] = useState<Row>()
  const [form, setForm] = useState(empty)
  const [filter, setFilter] = useState('')
  const [category, setCategory] = useState('')
  const [state, setState] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const { showSuccess } = useToast()
  const dirty = !same(form, selected?.draft || empty)
  const canLeave = () => !dirty || window.confirm('放弃未保存的编辑内容？')
  const visible = rows.filter(r => (!category || r.draft.category === category) &&
    (!state || status(r) === state) && [r.draft.title, ...r.draft.aliases, r.draft.answer, r.live?.title || '']
      .some(v => v.toLowerCase().includes(filter.trim().toLowerCase())))
  const reset = (row?: Row) => {
    setSelected(row)
    setForm(row?.draft || empty)
    setError('')
  }

  async function request(action: 'refresh' | 'save' | 'publish' | 'withdraw' | 'delete') {
    if (busy) return
    if (action === 'refresh' && !canLeave()) return
    if (action === 'publish' && !window.confirm('发布后，所有有知识库访问权限的用户均可通过配置的问法获得此答复。已确认内容准确且可共享？')) return
    if (action === 'withdraw' && !window.confirm('撤回后，新问答将不再使用此标准答案，草稿会保留。继续吗？')) return
    if (action === 'delete' && !window.confirm('永久删除这条未发布的草稿？')) return
    setError('')
    setBusy(true)
    try {
      if (action === 'refresh') {
        const { data } = await api.get<Row[]>(path)
        setRows(data)
        reset(data.find(r => r.id === selected?.id) || data[0])
        return
      }
      const url = path + '/' + selected?.id
      const config = { params: { revision: selected?.revision } }
      if (action === 'delete') {
        await api.delete(url, config)
        const remaining = rows.filter(r => r.id !== selected?.id)
        setRows(remaining)
        reset(remaining[0])
        showSuccess('草稿已删除')
        return
      }
      const payload = { ...form, aliases: form.aliases.map(v => v.trim()).filter(Boolean) }
      const { data } = action === 'save'
        ? selected ? await api.put<Row>(url, payload, config) : await api.post<Row>(path, payload)
        : await api.post<Row>(url + '/' + action, null, config)
      setRows([data, ...rows.filter(r => r.id !== data.id)])
      reset(data)
      setFilter('')
      setCategory('')
      setState('')
      showSuccess({save: '草稿已保存', publish: '已发布，新的问答立即生效', withdraw: '已撤回并保留草稿'}[action])
    } catch (err) {
      const message = isAxiosError(err) && err.response?.data?.detail
      setError(typeof message === 'string' ? message : '操作失败，请检查内容长度、问法数量或服务状态。')
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => { void request('refresh') }, [])
  useEffect(() => {
    if (!dirty) return
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  return <section className="overflow-hidden text-sm">
    <div className="px-5 py-4 border-b border-dark-500 flex flex-wrap items-center gap-3">
      <BookOpen className="text-indigo-300" size={20}/>
      <h3 className="font-semibold text-white text-base">标准问答</h3>
      <span className="text-gray-400">共 {rows.length} 条</span>
      <span className="text-emerald-300">{rows.filter(r => r.live).length} 条在线</span>
      <button className="ml-auto p-2 text-gray-400 hover:text-white" aria-label="刷新标准问答" disabled={busy} onClick={()=>request('refresh')}>
        <RefreshCw size={16} className={busy ? 'animate-spin' : ''}/></button>
      <button className="admin-primary" disabled={busy} onClick={()=>{if(canLeave()) reset()}}><Plus size={16}/>新建条目</button>
    </div>
    <div className="grid lg:grid-cols-[minmax(310px,34%)_1fr]">
      <div className="min-w-0 border-b lg:border-b-0 lg:border-r border-dark-500 bg-black/10 p-4">
        <div className="relative">
          <Search className="absolute top-3 left-3 text-gray-500" size={17}/>
          <input aria-label="搜索标准问答" className="standard-field !pl-10" placeholder="搜索问题、问法或答案" value={filter} onChange={e=>setFilter(e.target.value)}/>
        </div>
        <div className="flex gap-2 mt-3">
          <select aria-label="筛选知识分类" className="standard-field" value={category} onChange={e=>setCategory(e.target.value)}>
            <option value="">全部分类</option>{categories.map(c=><option key={c}>{c}</option>)}
          </select>
          <select aria-label="筛选发布状态" className="standard-field" value={state} onChange={e=>setState(e.target.value)}>
            <option value="">全部状态</option>{['草稿','已发布','待更新'].map(c=><option key={c}>{c}</option>)}
          </select>
        </div>
        <div className="mt-4 space-y-2 max-h-56 lg:max-h-[54vh] overflow-y-auto">
          {visible.map(r=><button key={r.id} disabled={busy} onClick={()=>{if(canLeave()) reset(r)}}
            className={cn('block w-full rounded-xl border p-3 text-left', selected?.id === r.id ? 'border-indigo-400/60 bg-indigo-500/10' : 'border-transparent hover:bg-dark-600')}>
            <span className="flex items-center justify-between gap-2 text-xs text-gray-400">{r.draft.category}
              <span className={status(r) === '已发布' ? 'text-emerald-300' : 'text-amber-300'}>{status(r)}</span></span>
            <strong className="block truncate mt-2 text-white font-medium">{r.draft.title}</strong>
            <span className="block mt-1 truncate text-xs text-gray-400">{r.draft.answer}</span>
          </button>)}
          {!visible.length && <div className="text-center text-gray-400 py-8">
            <FileText size={26} className="mx-auto mb-3 text-gray-500"/>
            {busy ? '正在读取…' : rows.length ? '没有匹配的条目' : '暂无标准问答'}
            {!rows.length && !busy && <p className="text-xs mt-2">可从下列模板开始，核对后再发布。</p>}
          </div>}
        </div>
        <div className="mt-4 pt-4 border-t border-dark-500">
          <p className="mb-2 text-xs text-gray-400">用模板新建草稿</p>
          <div className="flex gap-2 flex-wrap">{templates.map(t=><button key={t.category} disabled={busy} className="admin-link !text-xs"
            onClick={()=>{if(canLeave()){reset();setForm(t)}}}>{t.category}</button>)}</div>
        </div>
      </div>
      <fieldset disabled={busy} className="min-w-0 p-5 sm:p-6 space-y-4">
        <div className="flex items-center justify-between gap-3 flex-wrap">
          <h3 className="text-base text-white font-semibold">{selected ? '编辑条目' : '新建标准问答'}</h3>
          <span className="text-xs text-gray-400">{dirty ? '尚未保存' : selected ? status(selected)+' · '+new Date(selected.updated).toLocaleString() : '未发布'}</span>
        </div>
        <div className="grid sm:grid-cols-[9rem_1fr] gap-3">
          <label>业务分类<select className="standard-field mt-2" value={form.category} onChange={e=>setForm({...form,category:e.target.value})}>
            {categories.map(c=><option key={c}>{c}</option>)}</select></label>
          <label>标准问题<input maxLength={120} className="standard-field mt-2" placeholder="例如，如何申请退款？" value={form.title} onChange={e=>setForm({...form,title:e.target.value})}/></label>
        </div>
        <label className="block">其他问法 <span className="text-xs text-gray-400">选填，每行一句，最多 20 条</span>
          <textarea className="standard-field mt-2" rows={2} value={form.aliases.join('\n')} placeholder="怎么申请退款" onChange={e=>setForm({...form,aliases:e.target.value.split('\n')})}/></label>
        <label className="block">标准答案 <span className="float-right text-xs text-gray-400">{form.answer.length} / 2000</span>
          <textarea maxLength={2000} rows={6} className="standard-field mt-2" value={form.answer} placeholder="填写已核实的业务规则、适用条件和办理步骤。请勿填写客户隐私。" onChange={e=>setForm({...form,answer:e.target.value})}/></label>
        <p className="text-xs leading-5 text-gray-400">发布后，已授权用户的问题匹配标准问题或其他问法时，AI 优先引用该答案。保存草稿不会修改线上版本。</p>
        {selected?.live && <details className="rounded-lg bg-emerald-400/5 p-3 text-emerald-200">
          <summary className="cursor-pointer">查看当前线上版本</summary>
          <p className="mt-3">{selected.live.title}</p>
          <p className="text-xs mt-1">{selected.live.aliases.join(' · ')}</p>
          <p className="mt-2 whitespace-pre-wrap break-words">{selected.live.answer}</p>
        </details>}
        {error && <p role="alert" className="text-rose-300">{error}</p>}
        <div className="flex flex-wrap gap-3 items-center pt-1">
          {selected && (selected.live ? <button className="text-amber-300" disabled={dirty} onClick={()=>request('withdraw')}>撤回发布</button>
            : <button disabled={dirty} className="text-rose-300 flex items-center gap-1" onClick={()=>request('delete')}><Trash2 size={15}/>删除草稿</button>)}
          <button className="admin-secondary ml-auto" disabled={!dirty || form.title.trim().length < 2 || form.answer.trim().length < 2} onClick={()=>request('save')}>保存草稿</button>
          <button className="admin-primary" disabled={!selected || dirty || status(selected)==='已发布'} onClick={()=>request('publish')}>
            <CheckCircle2 size={16}/>{selected?.live ? '发布更新' : '发布到问答'}</button>
        </div>
      </fieldset>
    </div>
  </section>
}
