import { useCallback, useEffect, useState } from 'react'
import {
  ShoppingCart, Package, Receipt, ClipboardList, Users, Plus, X,
  RefreshCw, Search, Trash2, Edit3, Link2, Truck, CheckCircle2,
} from 'lucide-react'
import { cn } from '../utils'
import { useToast } from '../contexts/ToastContext'
import {
  getEcDashboard, getEcProducts, getEcProductFacets, createEcProduct, updateEcProduct,
  deleteEcProduct, getEcProductMaterials, linkEcProductMaterial, unlinkEcProductMaterial,
  getEcOrders, createEcOrder, shipEcOrder, updateEcOrderStatus,
  getEcInvoices, applyEcInvoice, issueEcInvoice,
  getEcFollowups, createEcFollowup, updateEcFollowup,
  getEcCustomers, getEcCustomer,
  type EcDashboard, type EcProduct, type EcOrder, type EcInvoice,
  type EcFollowup, type EcCustomer,
} from '../api'

type Tab = 'products' | 'orders' | 'invoices' | 'followups' | 'customers'

const TABS: { id: Tab; name: string; icon: any }[] = [
  { id: 'products', name: '商品', icon: Package },
  { id: 'orders', name: '订单', icon: ShoppingCart },
  { id: 'invoices', name: '发票', icon: Receipt },
  { id: 'followups', name: '跟单', icon: ClipboardList },
  { id: 'customers', name: '客户', icon: Users },
]

const ORDER_STATUS_LABELS: Record<string, { name: string; color: string }> = {
  pending_payment: { name: '待付款', color: 'text-yellow-400 bg-yellow-500/10' },
  paid: { name: '已付款', color: 'text-blue-400 bg-blue-500/10' },
  shipped: { name: '已发货', color: 'text-cyan-400 bg-cyan-500/10' },
  received: { name: '已收货', color: 'text-teal-400 bg-teal-500/10' },
  completed: { name: '已完成', color: 'text-green-400 bg-green-500/10' },
  refunding: { name: '退款中', color: 'text-orange-400 bg-orange-500/10' },
  refunded: { name: '已退款', color: 'text-red-400 bg-red-500/10' },
  cancelled: { name: '已取消', color: 'text-gray-400 bg-gray-500/10' },
}

const INVOICE_STATUS_LABELS: Record<string, { name: string; color: string }> = {
  applied: { name: '待开具', color: 'text-yellow-400 bg-yellow-500/10' },
  issued: { name: '已开具', color: 'text-green-400 bg-green-500/10' },
  delivered: { name: '已送达', color: 'text-blue-400 bg-blue-500/10' },
  voided: { name: '已作废', color: 'text-gray-400 bg-gray-500/10' },
}

const FOLLOWUP_STATUS_LABELS: Record<string, { name: string; color: string }> = {
  pending: { name: '待处理', color: 'text-yellow-400 bg-yellow-500/10' },
  processing: { name: '处理中', color: 'text-blue-400 bg-blue-500/10' },
  done: { name: '已完成', color: 'text-green-400 bg-green-500/10' },
}

const inputCls =
  'bg-dark-700 border border-dark-600 rounded-lg px-3 py-2 text-sm text-white placeholder-gray-500 focus:outline-none focus:border-accent-primary/60'
const btnPrimary =
  'px-3 py-1.5 bg-accent-primary text-dark-950 rounded-lg text-sm font-medium hover:bg-accent-primary/90 transition-colors flex items-center gap-1.5 disabled:opacity-50'
const btnGhost =
  'px-3 py-1.5 bg-dark-700 text-gray-300 rounded-lg text-sm hover:bg-dark-600 transition-colors flex items-center gap-1.5'

const errMsg = (e: any) =>
  e?.response?.data?.detail || e?.response?.data?.message || e?.message || '请求失败'

const money = (v: number | null | undefined) =>
  `¥${Number(v || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

const shortTime = (v: string | null | undefined) => (v ? v.replace('T', ' ').slice(0, 16) : '-')

function Modal({ title, onClose, children, wide }: {
  title: string; onClose: () => void; children: React.ReactNode; wide?: boolean
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={onClose} />
      <div className={cn(
        'relative bg-dark-800 border border-dark-600 rounded-2xl shadow-2xl w-full max-h-[85vh] flex flex-col',
        wide ? 'max-w-3xl' : 'max-w-lg'
      )}>
        <div className="flex items-center justify-between px-5 py-4 border-b border-dark-700">
          <h3 className="text-white font-medium">{title}</h3>
          <button onClick={onClose} className="p-1 rounded-full hover:bg-dark-700 text-gray-400">
            <X size={18} />
          </button>
        </div>
        <div className="p-5 overflow-y-auto">{children}</div>
      </div>
    </div>
  )
}

function StatCard({ label, value, sub, accent }: {
  label: string; value: string | number; sub?: string; accent?: string
}) {
  return (
    <div className="bg-dark-800 border border-dark-600 rounded-xl px-4 py-3 min-w-0">
      <p className="text-xs text-gray-500 truncate">{label}</p>
      <p className={cn('text-lg font-semibold text-white mt-0.5 truncate', accent)}>{value}</p>
      {sub && <p className="text-[11px] text-gray-500 mt-0.5 truncate">{sub}</p>}
    </div>
  )
}

export default function EcommerceView() {
  const { showToast } = useToast()
  const [tab, setTab] = useState<Tab>('products')
  const [dash, setDash] = useState<EcDashboard | null>(null)

  const loadDash = useCallback(async () => {
    try {
      setDash(await getEcDashboard())
    } catch (e: any) {
      showToast(errMsg(e), 'error')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    loadDash()
  }, [loadDash])

  return (
    <div className="flex-1 flex flex-col h-full overflow-hidden bg-dark-950">
      {/* 头部 */}
      <header className="h-16 px-6 flex items-center justify-between border-b border-dark-600 bg-dark-800/80 backdrop-blur-sm flex-shrink-0">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-full bg-gradient-to-br from-blue-500 to-indigo-600 flex items-center justify-center">
            <ShoppingCart size={20} className="text-white" />
          </div>
          <div>
            <h2 className="font-medium text-white">电商数据中心</h2>
            <p className="text-xs text-gray-500">商品 · 订单 · 发票 · 跟单 · 客户画像（Mock 数据，可接真实店铺）</p>
          </div>
        </div>
        <button onClick={loadDash} className={btnGhost}>
          <RefreshCw size={14} /> 刷新
        </button>
      </header>

      {/* 指标条 */}
      {dash && (
        <div className="px-6 py-3 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2 border-b border-dark-700 flex-shrink-0">
          <StatCard label="累计 GMV" value={money(dash.gmv_total)} sub={`近7天 ${money(dash.gmv_7d)}`} accent="text-accent-primary" />
          <StatCard label="订单数" value={dash.orders_total} sub={`跨境占比 ${(dash.cross_border_ratio * 100).toFixed(1)}%`} />
          <StatCard label="在售商品" value={dash.products_on} />
          <StatCard label="客户数" value={dash.customers} sub={`已绑微信 ${dash.wxid_linked_customers}`} />
          <StatCard label="待办跟单" value={dash.followups_open} sub={`逾期 ${dash.followups_overdue}`} accent={dash.followups_overdue > 0 ? 'text-yellow-400' : undefined} />
          <StatCard label="退款率" value={`${(dash.refund_ratio * 100).toFixed(1)}%`} sub={`待开票 ${dash.invoices_pending}`} />
        </div>
      )}

      {/* Tab 切换 */}
      <div className="px-6 pt-3 flex gap-1 border-b border-dark-700 flex-shrink-0">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={cn(
              'px-4 py-2 text-sm rounded-t-lg flex items-center gap-2 transition-colors',
              tab === t.id
                ? 'bg-dark-800 text-white border border-dark-600 border-b-transparent -mb-px'
                : 'text-gray-400 hover:text-gray-200'
            )}
          >
            <t.icon size={15} /> {t.name}
          </button>
        ))}
      </div>

      <div className="flex-1 overflow-y-auto px-6 py-4">
        {tab === 'products' && <ProductsTab onError={(m) => showToast(m, 'error')} onOk={(m) => showToast(m, 'success')} refreshDash={loadDash} />}
        {tab === 'orders' && <OrdersTab onError={(m) => showToast(m, 'error')} onOk={(m) => showToast(m, 'success')} refreshDash={loadDash} />}
        {tab === 'invoices' && <InvoicesTab onError={(m) => showToast(m, 'error')} onOk={(m) => showToast(m, 'success')} refreshDash={loadDash} />}
        {tab === 'followups' && <FollowupsTab onError={(m) => showToast(m, 'error')} onOk={(m) => showToast(m, 'success')} refreshDash={loadDash} />}
        {tab === 'customers' && <CustomersTab onError={(m) => showToast(m, 'error')} />}
      </div>
    </div>
  )
}

// ==================== 商品 ====================

const EMPTY_PRODUCT_FORM = {
  sku: '', name: '', category: '数码家电', price: 0, cost: 0, stock: 0,
  platform: '私域商城', shop_name: '', is_cross_border: false, hs_code: '',
  description: '', status: 'on',
}

function ProductsTab({ onError, onOk, refreshDash }: {
  onError: (m: string) => void; onOk: (m: string) => void; refreshDash: () => void
}) {
  const [items, setItems] = useState<EcProduct[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [category, setCategory] = useState('')
  const [facets, setFacets] = useState<{ categories: string[]; platforms: string[] }>({ categories: [], platforms: [] })
  const [editing, setEditing] = useState<EcProduct | null>(null)
  const [creating, setCreating] = useState(false)
  const [form, setForm] = useState({ ...EMPTY_PRODUCT_FORM })
  const [materialDlg, setMaterialDlg] = useState<EcProduct | null>(null)

  const pageSize = 20

  const load = useCallback(async () => {
    try {
      const res = await getEcProducts({ search: search || undefined, category: category || undefined, page, page_size: pageSize })
      setItems(res.items)
      setTotal(res.total)
    } catch (e: any) {
      onError(errMsg(e))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, category, page])

  useEffect(() => {
    load()
  }, [load])
  useEffect(() => {
    getEcProductFacets().then(setFacets).catch(() => {})
  }, [])

  const openCreate = () => {
    setForm({ ...EMPTY_PRODUCT_FORM })
    setCreating(true)
    setEditing(null)
  }
  const openEdit = (p: EcProduct) => {
    setForm({
      sku: p.sku, name: p.name, category: p.category || '', price: p.price, cost: p.cost,
      stock: p.stock, platform: p.platform || '', shop_name: p.shop_name || '',
      is_cross_border: p.is_cross_border, hs_code: p.hs_code || '', description: p.description || '',
      status: p.status,
    })
    setEditing(p)
    setCreating(false)
  }

  const save = async () => {
    try {
      if (editing) {
        await updateEcProduct(editing.id, form as any)
        onOk('商品已更新')
      } else {
        if (!form.sku || !form.name) { onError('SKU 和名称必填'); return }
        await createEcProduct(form)
        onOk('商品已创建')
      }
      setCreating(false); setEditing(null)
      load(); refreshDash()
      getEcProductFacets().then(setFacets).catch(() => {})
    } catch (e: any) {
      onError(errMsg(e))
    }
  }

  const remove = async (p: EcProduct) => {
    try {
      const res = await deleteEcProduct(p.id)
      onOk(res.note || '已删除')
      load(); refreshDash()
    } catch (e: any) {
      onError(errMsg(e))
    }
  }

  const toggleStatus = async (p: EcProduct) => {
    try {
      await updateEcProduct(p.id, { status: p.status === 'on' ? 'off' : 'on' } as any)
      load(); refreshDash()
    } catch (e: any) {
      onError(errMsg(e))
    }
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <div className="relative">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-500" />
          <input
            value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1) }}
            placeholder="搜索名称/SKU"
            className={cn(inputCls, 'pl-8 w-52')}
          />
        </div>
        <select value={category} onChange={(e) => { setCategory(e.target.value); setPage(1) }} className={inputCls}>
          <option value="">全部类目</option>
          {facets.categories.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        <button onClick={load} className={btnGhost}><RefreshCw size={14} /></button>
        <div className="flex-1" />
        <button onClick={openCreate} className={btnPrimary}><Plus size={14} /> 新增商品</button>
      </div>

      <div className="bg-dark-800 border border-dark-600 rounded-xl overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-gray-500 border-b border-dark-700">
              <th className="px-3 py-2 font-medium">SKU</th>
              <th className="px-3 py-2 font-medium">名称</th>
              <th className="px-3 py-2 font-medium">类目</th>
              <th className="px-3 py-2 font-medium text-right">价格</th>
              <th className="px-3 py-2 font-medium text-right">库存</th>
              <th className="px-3 py-2 font-medium text-right">销量</th>
              <th className="px-3 py-2 font-medium">平台</th>
              <th className="px-3 py-2 font-medium">状态</th>
              <th className="px-3 py-2 font-medium text-right">操作</th>
            </tr>
          </thead>
          <tbody>
            {items.map((p) => (
              <tr key={p.id} className="border-b border-dark-700/50 hover:bg-dark-700/30">
                <td className="px-3 py-2 text-gray-400 font-mono text-xs">{p.sku}</td>
                <td className="px-3 py-2 text-white">
                  {p.name}
                  {p.is_cross_border && <span className="ml-1.5 text-[10px] px-1.5 py-0.5 rounded bg-indigo-500/20 text-indigo-400">跨境</span>}
                </td>
                <td className="px-3 py-2 text-gray-400">{p.category || '-'}</td>
                <td className="px-3 py-2 text-right text-gray-300">{money(p.price)}</td>
                <td className={cn('px-3 py-2 text-right', p.stock <= 10 ? 'text-yellow-400' : 'text-gray-300')}>{p.stock}</td>
                <td className="px-3 py-2 text-right text-gray-300">{p.sales_count}</td>
                <td className="px-3 py-2 text-gray-400">{p.platform || '-'}</td>
                <td className="px-3 py-2">
                  <span className={cn('px-2 py-0.5 text-xs rounded-full', p.status === 'on' ? 'bg-green-500/10 text-green-400' : 'bg-gray-500/10 text-gray-400')}>
                    {p.status === 'on' ? '在售' : '下架'}
                  </span>
                </td>
                <td className="px-3 py-2">
                  <div className="flex justify-end gap-1">
                    <button title="关联素材" onClick={() => setMaterialDlg(p)} className="p-1.5 rounded-lg text-gray-400 hover:text-accent-primary hover:bg-dark-600"><Link2 size={14} /></button>
                    <button title={p.status === 'on' ? '下架' : '上架'} onClick={() => toggleStatus(p)} className="p-1.5 rounded-lg text-gray-400 hover:text-yellow-400 hover:bg-dark-600"><RefreshCw size={14} /></button>
                    <button title="编辑" onClick={() => openEdit(p)} className="p-1.5 rounded-lg text-gray-400 hover:text-white hover:bg-dark-600"><Edit3 size={14} /></button>
                    <button title="删除" onClick={() => remove(p)} className="p-1.5 rounded-lg text-gray-400 hover:text-red-400 hover:bg-dark-600"><Trash2 size={14} /></button>
                  </div>
                </td>
              </tr>
            ))}
            {items.length === 0 && (
              <tr><td colSpan={9} className="px-3 py-10 text-center text-gray-500">暂无商品，可在「渠道接入」里同步店铺商品</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <Pagination page={page} pageSize={pageSize} total={total} onPage={setPage} />

      {(creating || editing) && (
        <Modal title={editing ? `编辑商品 #${editing.id}` : '新增商品'} onClose={() => { setCreating(false); setEditing(null) }}>
          <div className="grid grid-cols-2 gap-3">
            <label className="text-sm text-gray-400">SKU*<input className={cn(inputCls, 'mt-1 w-full')} value={form.sku} disabled={!!editing} onChange={(e) => setForm({ ...form, sku: e.target.value })} /></label>
            <label className="text-sm text-gray-400">名称*<input className={cn(inputCls, 'mt-1 w-full')} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label className="text-sm text-gray-400">类目<input className={cn(inputCls, 'mt-1 w-full')} value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} /></label>
            <label className="text-sm text-gray-400">平台<input className={cn(inputCls, 'mt-1 w-full')} value={form.platform} onChange={(e) => setForm({ ...form, platform: e.target.value })} /></label>
            <label className="text-sm text-gray-400">售价<input type="number" step="0.01" className={cn(inputCls, 'mt-1 w-full')} value={form.price} onChange={(e) => setForm({ ...form, price: Number(e.target.value) })} /></label>
            <label className="text-sm text-gray-400">成本<input type="number" step="0.01" className={cn(inputCls, 'mt-1 w-full')} value={form.cost} onChange={(e) => setForm({ ...form, cost: Number(e.target.value) })} /></label>
            <label className="text-sm text-gray-400">库存<input type="number" className={cn(inputCls, 'mt-1 w-full')} value={form.stock} onChange={(e) => setForm({ ...form, stock: Number(e.target.value) })} /></label>
            <label className="text-sm text-gray-400">店铺名<input className={cn(inputCls, 'mt-1 w-full')} value={form.shop_name} onChange={(e) => setForm({ ...form, shop_name: e.target.value })} /></label>
            <label className="flex items-center gap-2 text-sm text-gray-300 col-span-2">
              <input type="checkbox" checked={form.is_cross_border} onChange={(e) => setForm({ ...form, is_cross_border: e.target.checked })} />
              跨境商品
              {form.is_cross_border && (
                <input placeholder="HS 编码" className={cn(inputCls, 'flex-1')} value={form.hs_code} onChange={(e) => setForm({ ...form, hs_code: e.target.value })} />
              )}
            </label>
            <label className="text-sm text-gray-400 col-span-2">描述<textarea rows={2} className={cn(inputCls, 'mt-1 w-full')} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
          </div>
          <div className="flex justify-end gap-2 mt-4">
            <button onClick={() => { setCreating(false); setEditing(null) }} className={btnGhost}>取消</button>
            <button onClick={save} className={btnPrimary}>保存</button>
          </div>
        </Modal>
      )}

      {materialDlg && (
        <MaterialDialog product={materialDlg} onClose={() => setMaterialDlg(null)} onError={onError} onOk={onOk} />
      )}
    </div>
  )
}

function MaterialDialog({ product, onClose, onError, onOk }: {
  product: EcProduct; onClose: () => void; onError: (m: string) => void; onOk: (m: string) => void
}) {
  const [links, setLinks] = useState<{ id: number; material_id: number; kind: string }[]>([])
  const [materialId, setMaterialId] = useState('')
  const [kind, setKind] = useState('main_image')

  const load = () => {
    getEcProductMaterials(product.id).then((r) => setLinks(r.items)).catch((e) => onError(errMsg(e)))
  }
  useEffect(load, [])

  const addLink = async () => {
    if (!materialId) { onError('请输入素材 ID'); return }
    try {
      const res = await linkEcProductMaterial(product.id, Number(materialId), kind)
      onOk(res.note || '已关联素材')
      setMaterialId('')
      load()
    } catch (e: any) {
      onError(errMsg(e))
    }
  }

  return (
    <Modal title={`素材关联 · ${product.name}`} onClose={onClose}>
      <div className="space-y-2 mb-4">
        {links.map((l) => (
          <div key={l.id} className="flex items-center justify-between bg-dark-700/50 rounded-lg px-3 py-2 text-sm">
            <span className="text-gray-300">素材 #{l.material_id} <span className="text-gray-500">({l.kind})</span></span>
            <button
              onClick={async () => { await unlinkEcProductMaterial(l.id); load() }}
              className="text-gray-500 hover:text-red-400"
            ><Trash2 size={14} /></button>
          </div>
        ))}
        {links.length === 0 && <p className="text-sm text-gray-500">尚未关联任何素材</p>}
      </div>
      <div className="flex gap-2">
        <input placeholder="素材 ID（见素材库）" className={cn(inputCls, 'flex-1')} value={materialId} onChange={(e) => setMaterialId(e.target.value)} />
        <select className={inputCls} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="main_image">主图</option>
          <option value="detail">详情</option>
          <option value="video">视频</option>
          <option value="poster">海报</option>
        </select>
        <button onClick={addLink} className={btnPrimary}>关联</button>
      </div>
    </Modal>
  )
}

// ==================== 订单 ====================

function OrdersTab({ onError, onOk, refreshDash }: {
  onError: (m: string) => void; onOk: (m: string) => void; refreshDash: () => void
}) {
  const [items, setItems] = useState<EcOrder[]>([])
  const [total, setTotal] = useState(0)
  const [amountSum, setAmountSum] = useState(0)
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const [shipDlg, setShipDlg] = useState<EcOrder | null>(null)
  const [createDlg, setCreateDlg] = useState(false)
  const pageSize = 20

  const load = useCallback(async () => {
    try {
      const res = await getEcOrders({ status: status || undefined, search: search || undefined, page, page_size: pageSize })
      setItems(res.items); setTotal(res.total); setAmountSum(res.filtered_amount_sum)
    } catch (e: any) {
      onError(errMsg(e))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status, search, page])

  useEffect(() => { load() }, [load])

  const setOrderStatus = async (o: EcOrder, s: string) => {
    try {
      await updateEcOrderStatus(o.id, s)
      onOk(`订单 ${o.order_no} → ${ORDER_STATUS_LABELS[s]?.name || s}`)
      load(); refreshDash()
    } catch (e: any) { onError(errMsg(e)) }
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <div className="relative">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-500" />
          <input value={search} onChange={(e) => { setSearch(e.target.value); setPage(1) }} placeholder="订单号/快递单号" className={cn(inputCls, 'pl-8 w-52')} />
        </div>
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1) }} className={inputCls}>
          <option value="">全部状态</option>
          {Object.entries(ORDER_STATUS_LABELS).map(([k, v]) => <option key={k} value={k}>{v.name}</option>)}
        </select>
        <span className="text-xs text-gray-500">筛选结果实付合计 <span className="text-accent-primary font-medium">{money(amountSum)}</span></span>
        <div className="flex-1" />
        <button onClick={() => setCreateDlg(true)} className={btnPrimary}><Plus size={14} /> 手工建单</button>
      </div>

      <div className="bg-dark-800 border border-dark-600 rounded-xl overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-gray-500 border-b border-dark-700">
              <th className="px-3 py-2 font-medium">订单号</th>
              <th className="px-3 py-2 font-medium">平台</th>
              <th className="px-3 py-2 font-medium">客户</th>
              <th className="px-3 py-2 font-medium text-right">实付</th>
              <th className="px-3 py-2 font-medium">状态</th>
              <th className="px-3 py-2 font-medium">物流</th>
              <th className="px-3 py-2 font-medium">下单时间</th>
              <th className="px-3 py-2 font-medium text-right">操作</th>
            </tr>
          </thead>
          <tbody>
            {items.map((o) => (
              <tr key={o.id} className="border-b border-dark-700/50 hover:bg-dark-700/30">
                <td className="px-3 py-2 text-gray-300 font-mono text-xs">
                  {o.order_no}
                  {o.is_cross_border && <span className="ml-1.5 text-[10px] px-1.5 py-0.5 rounded bg-indigo-500/20 text-indigo-400">跨境</span>}
                </td>
                <td className="px-3 py-2 text-gray-400">{o.platform || '-'}</td>
                <td className="px-3 py-2 text-gray-300">{o.customer_name || `#${o.customer_id}`}</td>
                <td className="px-3 py-2 text-right text-white">{money(o.paid_amount)}</td>
                <td className="px-3 py-2">
                  <span className={cn('px-2 py-0.5 text-xs rounded-full', ORDER_STATUS_LABELS[o.status]?.color || 'bg-gray-500/10 text-gray-400')}>
                    {ORDER_STATUS_LABELS[o.status]?.name || o.status}
                  </span>
                </td>
                <td className="px-3 py-2 text-xs text-gray-400">
                  {o.tracking_no ? `${o.courier || ''} ${o.tracking_no}` : o.customs_status ? `清关：${o.customs_status}` : '-'}
                </td>
                <td className="px-3 py-2 text-xs text-gray-500">{shortTime(o.ordered_at)}</td>
                <td className="px-3 py-2">
                  <div className="flex justify-end gap-1">
                    {o.status === 'paid' && (
                      <button onClick={() => setShipDlg(o)} className={cn(btnGhost, 'px-2 py-1 text-xs')}><Truck size={12} /> 发货</button>
                    )}
                    {o.status === 'shipped' && (
                      <button onClick={() => setOrderStatus(o, 'completed')} className={cn(btnGhost, 'px-2 py-1 text-xs')}><CheckCircle2 size={12} /> 完成</button>
                    )}
                    {o.status === 'pending_payment' && (
                      <button onClick={() => setOrderStatus(o, 'paid')} className={cn(btnGhost, 'px-2 py-1 text-xs')}>标记已付</button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
            {items.length === 0 && (
              <tr><td colSpan={8} className="px-3 py-10 text-center text-gray-500">暂无订单，可在「渠道接入」里同步店铺订单</td></tr>
            )}
          </tbody>
        </table>
      </div>
      <Pagination page={page} pageSize={pageSize} total={total} onPage={setPage} />

      {shipDlg && <ShipDialog order={shipDlg} onClose={() => setShipDlg(null)} onDone={() => { setShipDlg(null); load(); refreshDash() }} onError={onError} onOk={onOk} />}
      {createDlg && <CreateOrderDialog onClose={() => setCreateDlg(false)} onDone={() => { setCreateDlg(false); load(); refreshDash() }} onError={onError} onOk={onOk} />}
    </div>
  )
}

function ShipDialog({ order, onClose, onDone, onError, onOk }: {
  order: EcOrder; onClose: () => void; onDone: () => void; onError: (m: string) => void; onOk: (m: string) => void
}) {
  const [courier, setCourier] = useState('顺丰速运')
  const [trackingNo, setTrackingNo] = useState('')
  const [customsStatus, setCustomsStatus] = useState('')

  const submit = async () => {
    try {
      await shipEcOrder(order.id, {
        courier,
        tracking_no: trackingNo || undefined,
        customs_status: order.is_cross_border && customsStatus ? customsStatus : undefined,
      })
      onOk('已发货')
      onDone()
    } catch (e: any) { onError(errMsg(e)) }
  }

  return (
    <Modal title={`发货 · ${order.order_no}`} onClose={onClose}>
      <div className="space-y-3">
        <label className="block text-sm text-gray-400">快递公司
          <select className={cn(inputCls, 'mt-1 w-full')} value={courier} onChange={(e) => setCourier(e.target.value)}>
            {['顺丰速运', '中通快递', '圆通速递', '京东物流', '韵达快递', 'EMS'].map((c) => <option key={c}>{c}</option>)}
          </select>
        </label>
        <label className="block text-sm text-gray-400">运单号（留空自动生成）
          <input className={cn(inputCls, 'mt-1 w-full')} value={trackingNo} onChange={(e) => setTrackingNo(e.target.value)} />
        </label>
        {order.is_cross_border && (
          <label className="block text-sm text-gray-400">清关状态
            <select className={cn(inputCls, 'mt-1 w-full')} value={customsStatus} onChange={(e) => setCustomsStatus(e.target.value)}>
              <option value="">不修改</option>
              <option>待申报</option>
              <option>清关中</option>
              <option>已放行</option>
            </select>
          </label>
        )}
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className={btnGhost}>取消</button>
          <button onClick={submit} className={btnPrimary}>确认发货</button>
        </div>
      </div>
    </Modal>
  )
}

function CreateOrderDialog({ onClose, onDone, onError, onOk }: {
  onClose: () => void; onDone: () => void; onError: (m: string) => void; onOk: (m: string) => void
}) {
  const [customerId, setCustomerId] = useState('')
  const [lines, setLines] = useState<{ product_id: string; qty: string }[]>([{ product_id: '', qty: '1' }])
  const [invoiceRequired, setInvoiceRequired] = useState(false)

  const submit = async () => {
    try {
      const items = lines
        .filter((l) => l.product_id)
        .map((l) => ({ product_id: Number(l.product_id), qty: Number(l.qty) || 1 }))
      if (!customerId || items.length === 0) { onError('请填写客户 ID 和至少一个商品'); return }
      const o = await createEcOrder({ customer_id: Number(customerId), items, invoice_required: invoiceRequired })
      onOk(`订单已创建：${o.order_no}`)
      onDone()
    } catch (e: any) { onError(errMsg(e)) }
  }

  return (
    <Modal title="手工建单" onClose={onClose}>
      <div className="space-y-3">
        <label className="block text-sm text-gray-400">客户 ID（见「客户」页）
          <input className={cn(inputCls, 'mt-1 w-full')} value={customerId} onChange={(e) => setCustomerId(e.target.value)} />
        </label>
        <div className="text-sm text-gray-400">商品行</div>
        {lines.map((l, i) => (
          <div key={i} className="flex gap-2">
            <input placeholder="商品 ID" className={cn(inputCls, 'flex-1')} value={l.product_id}
              onChange={(e) => setLines(lines.map((x, j) => (j === i ? { ...x, product_id: e.target.value } : x)))} />
            <input placeholder="数量" type="number" className={cn(inputCls, 'w-24')} value={l.qty}
              onChange={(e) => setLines(lines.map((x, j) => (j === i ? { ...x, qty: e.target.value } : x)))} />
            <button className="text-gray-500 hover:text-red-400 px-1" onClick={() => setLines(lines.filter((_, j) => j !== i))}><X size={14} /></button>
          </div>
        ))}
        <button className={btnGhost} onClick={() => setLines([...lines, { product_id: '', qty: '1' }])}><Plus size={12} /> 加一行</button>
        <label className="flex items-center gap-2 text-sm text-gray-300">
          <input type="checkbox" checked={invoiceRequired} onChange={(e) => setInvoiceRequired(e.target.checked)} /> 需要发票
        </label>
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className={btnGhost}>取消</button>
          <button onClick={submit} className={btnPrimary}>创建订单</button>
        </div>
      </div>
    </Modal>
  )
}

// ==================== 发票 ====================

function InvoicesTab({ onError, onOk, refreshDash }: {
  onError: (m: string) => void; onOk: (m: string) => void; refreshDash: () => void
}) {
  const [items, setItems] = useState<EcInvoice[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('')
  const [applyDlg, setApplyDlg] = useState(false)
  const pageSize = 20

  const load = useCallback(async () => {
    try {
      const res = await getEcInvoices({ status: status || undefined, page, page_size: pageSize })
      setItems(res.items); setTotal(res.total)
    } catch (e: any) { onError(errMsg(e)) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status, page])

  useEffect(() => { load() }, [load])

  const issue = async (v: EcInvoice) => {
    try {
      const res = await issueEcInvoice(v.id)
      onOk(`发票已开具：${res.invoice_no}`)
      load(); refreshDash()
    } catch (e: any) { onError(errMsg(e)) }
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1) }} className={inputCls}>
          <option value="">全部状态</option>
          {Object.entries(INVOICE_STATUS_LABELS).map(([k, v]) => <option key={k} value={k}>{v.name}</option>)}
        </select>
        <div className="flex-1" />
        <button onClick={() => setApplyDlg(true)} className={btnPrimary}><Plus size={14} /> 申请开票</button>
      </div>

      <div className="bg-dark-800 border border-dark-600 rounded-xl overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-gray-500 border-b border-dark-700">
              <th className="px-3 py-2 font-medium">发票号</th>
              <th className="px-3 py-2 font-medium">订单号</th>
              <th className="px-3 py-2 font-medium">客户</th>
              <th className="px-3 py-2 font-medium">抬头</th>
              <th className="px-3 py-2 font-medium">类型</th>
              <th className="px-3 py-2 font-medium text-right">金额</th>
              <th className="px-3 py-2 font-medium">状态</th>
              <th className="px-3 py-2 font-medium text-right">操作</th>
            </tr>
          </thead>
          <tbody>
            {items.map((v) => (
              <tr key={v.id} className="border-b border-dark-700/50 hover:bg-dark-700/30">
                <td className="px-3 py-2 text-gray-400 font-mono text-xs">{v.invoice_no || '-'}</td>
                <td className="px-3 py-2 text-gray-400 font-mono text-xs">{v.order_no || `#${v.order_id}`}</td>
                <td className="px-3 py-2 text-gray-300">{v.customer_name || '-'}</td>
                <td className="px-3 py-2 text-gray-300">{v.title || '-'}</td>
                <td className="px-3 py-2 text-gray-400">{v.invoice_type}</td>
                <td className="px-3 py-2 text-right text-gray-300">{money(v.amount)}</td>
                <td className="px-3 py-2">
                  <span className={cn('px-2 py-0.5 text-xs rounded-full', INVOICE_STATUS_LABELS[v.status]?.color || 'bg-gray-500/10 text-gray-400')}>
                    {INVOICE_STATUS_LABELS[v.status]?.name || v.status}
                  </span>
                </td>
                <td className="px-3 py-2 text-right">
                  {v.status === 'applied' && (
                    <button onClick={() => issue(v)} className={cn(btnGhost, 'px-2 py-1 text-xs')}>开具</button>
                  )}
                </td>
              </tr>
            ))}
            {items.length === 0 && <tr><td colSpan={8} className="px-3 py-10 text-center text-gray-500">暂无发票申请</td></tr>}
          </tbody>
        </table>
      </div>
      <Pagination page={page} pageSize={pageSize} total={total} onPage={setPage} />

      {applyDlg && <ApplyInvoiceDialog onClose={() => setApplyDlg(false)} onDone={() => { setApplyDlg(false); load(); refreshDash() }} onError={onError} onOk={onOk} />}
    </div>
  )
}

function ApplyInvoiceDialog({ onClose, onDone, onError, onOk }: {
  onClose: () => void; onDone: () => void; onError: (m: string) => void; onOk: (m: string) => void
}) {
  const [orderId, setOrderId] = useState('')
  const [title, setTitle] = useState('')
  const [taxNo, setTaxNo] = useState('')
  const [type, setType] = useState('电子普票')

  const submit = async () => {
    if (!orderId) { onError('请填写订单 ID'); return }
    try {
      await applyEcInvoice({ order_id: Number(orderId), title: title || undefined, tax_no: taxNo || undefined, invoice_type: type })
      onOk('开票申请已提交')
      onDone()
    } catch (e: any) { onError(errMsg(e)) }
  }

  return (
    <Modal title="申请开票" onClose={onClose}>
      <div className="space-y-3">
        <label className="block text-sm text-gray-400">订单 ID
          <input className={cn(inputCls, 'mt-1 w-full')} value={orderId} onChange={(e) => setOrderId(e.target.value)} />
        </label>
        <label className="block text-sm text-gray-400">发票抬头
          <input className={cn(inputCls, 'mt-1 w-full')} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="个人 / 公司名称" />
        </label>
        <label className="block text-sm text-gray-400">税号（专票必填）
          <input className={cn(inputCls, 'mt-1 w-full')} value={taxNo} onChange={(e) => setTaxNo(e.target.value)} />
        </label>
        <label className="block text-sm text-gray-400">类型
          <select className={cn(inputCls, 'mt-1 w-full')} value={type} onChange={(e) => setType(e.target.value)}>
            <option>电子普票</option>
            <option>增值税专票</option>
          </select>
        </label>
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className={btnGhost}>取消</button>
          <button onClick={submit} className={btnPrimary}>提交申请</button>
        </div>
      </div>
    </Modal>
  )
}

// ==================== 跟单 ====================

function FollowupsTab({ onError, onOk, refreshDash }: {
  onError: (m: string) => void; onOk: (m: string) => void; refreshDash: () => void
}) {
  const [items, setItems] = useState<EcFollowup[]>([])
  const [stages, setStages] = useState<string[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('')
  const [stage, setStage] = useState('')
  const [createDlg, setCreateDlg] = useState(false)
  const pageSize = 20

  const load = useCallback(async () => {
    try {
      const res = await getEcFollowups({ status: status || undefined, stage: stage || undefined, page, page_size: pageSize })
      setItems(res.items); setTotal(res.total); setStages(res.stages)
    } catch (e: any) { onError(errMsg(e)) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status, stage, page])

  useEffect(() => { load() }, [load])

  const finish = async (f: EcFollowup) => {
    try {
      await updateEcFollowup(f.id, { status: 'done' })
      onOk('任务已完成')
      load(); refreshDash()
    } catch (e: any) { onError(errMsg(e)) }
  }
  const start = async (f: EcFollowup) => {
    try {
      await updateEcFollowup(f.id, { status: 'processing' })
      load()
    } catch (e: any) { onError(errMsg(e)) }
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <select value={stage} onChange={(e) => { setStage(e.target.value); setPage(1) }} className={inputCls}>
          <option value="">全部阶段</option>
          {stages.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <select value={status} onChange={(e) => { setStatus(e.target.value); setPage(1) }} className={inputCls}>
          <option value="">全部状态</option>
          {Object.entries(FOLLOWUP_STATUS_LABELS).map(([k, v]) => <option key={k} value={k}>{v.name}</option>)}
        </select>
        <div className="flex-1" />
        <button onClick={() => setCreateDlg(true)} className={btnPrimary}><Plus size={14} /> 新建跟单</button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        {items.map((f) => (
          <div key={f.id} className="bg-dark-800 border border-dark-600 rounded-xl p-4">
            <div className="flex items-center justify-between mb-1">
              <div className="flex items-center gap-2">
                <span className="px-2 py-0.5 text-xs rounded-full bg-accent-primary/15 text-accent-primary">{f.stage}</span>
                <span className={cn('px-2 py-0.5 text-xs rounded-full', FOLLOWUP_STATUS_LABELS[f.status]?.color || 'bg-gray-500/10 text-gray-400')}>
                  {FOLLOWUP_STATUS_LABELS[f.status]?.name || f.status}
                </span>
              </div>
              <span className="text-xs text-gray-500">{f.next_action_at ? `计划 ${f.next_action_at}` : ''}</span>
            </div>
            <p className="text-white text-sm font-medium">{f.title}</p>
            {f.content && <p className="text-gray-400 text-xs mt-1 line-clamp-2">{f.content}</p>}
            <div className="flex items-center justify-between mt-3">
              <span className="text-xs text-gray-500">
                客户：{f.customer_name || `#${f.customer_id}`}{f.order_no ? ` · 订单 ${f.order_no}` : ''} · {f.assignee}
              </span>
              <div className="flex gap-1">
                {f.status === 'pending' && <button onClick={() => start(f)} className={cn(btnGhost, 'px-2 py-1 text-xs')}>开始处理</button>}
                {f.status !== 'done' && <button onClick={() => finish(f)} className={cn(btnGhost, 'px-2 py-1 text-xs')}><CheckCircle2 size={12} /> 完成</button>}
              </div>
            </div>
          </div>
        ))}
        {items.length === 0 && <p className="text-gray-500 text-sm col-span-2 py-10 text-center">暂无跟单任务</p>}
      </div>
      <Pagination page={page} pageSize={pageSize} total={total} onPage={setPage} />

      {createDlg && <CreateFollowupDialog stages={stages} onClose={() => setCreateDlg(false)} onDone={() => { setCreateDlg(false); load(); refreshDash() }} onError={onError} onOk={onOk} />}
    </div>
  )
}

function CreateFollowupDialog({ stages, onClose, onDone, onError, onOk }: {
  stages: string[]; onClose: () => void; onDone: () => void; onError: (m: string) => void; onOk: (m: string) => void
}) {
  const [customerId, setCustomerId] = useState('')
  const [stage, setStage] = useState(stages[0] || '售后回访')
  const [title, setTitle] = useState('')
  const [content, setContent] = useState('')
  const [assignee, setAssignee] = useState('客服小张')
  const [nextAt, setNextAt] = useState('')

  const submit = async () => {
    if (!customerId) { onError('请填写客户 ID'); return }
    try {
      await createEcFollowup({
        customer_id: Number(customerId), stage, title: title || undefined,
        content: content || undefined, assignee, next_action_at: nextAt || undefined,
      })
      onOk('跟单任务已创建')
      onDone()
    } catch (e: any) { onError(errMsg(e)) }
  }

  return (
    <Modal title="新建跟单任务" onClose={onClose}>
      <div className="space-y-3">
        <label className="block text-sm text-gray-400">客户 ID（见「客户」页）
          <input className={cn(inputCls, 'mt-1 w-full')} value={customerId} onChange={(e) => setCustomerId(e.target.value)} />
        </label>
        <div className="grid grid-cols-2 gap-3">
          <label className="block text-sm text-gray-400">阶段
            <select className={cn(inputCls, 'mt-1 w-full')} value={stage} onChange={(e) => setStage(e.target.value)}>
              {(stages.length ? stages : ['催付', '物流跟踪', '清关跟踪', '售后回访', '好评邀约', '复购激活', '退款跟进']).map((s) => <option key={s}>{s}</option>)}
            </select>
          </label>
          <label className="block text-sm text-gray-400">负责人
            <input className={cn(inputCls, 'mt-1 w-full')} value={assignee} onChange={(e) => setAssignee(e.target.value)} />
          </label>
        </div>
        <label className="block text-sm text-gray-400">标题（留空自动生成）
          <input className={cn(inputCls, 'mt-1 w-full')} value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label className="block text-sm text-gray-400">内容
          <textarea rows={3} className={cn(inputCls, 'mt-1 w-full')} value={content} onChange={(e) => setContent(e.target.value)} />
        </label>
        <label className="block text-sm text-gray-400">下次跟进日期
          <input type="date" className={cn(inputCls, 'mt-1 w-full')} value={nextAt} onChange={(e) => setNextAt(e.target.value)} />
        </label>
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className={btnGhost}>取消</button>
          <button onClick={submit} className={btnPrimary}>创建</button>
        </div>
      </div>
    </Modal>
  )
}

// ==================== 客户 ====================

function CustomersTab({ onError }: { onError: (m: string) => void }) {
  const [items, setItems] = useState<EcCustomer[]>([])
  const [total, setTotal] = useState(0)
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [onlyLinked, setOnlyLinked] = useState(false)
  const [detail, setDetail] = useState<EcCustomer | null>(null)
  const pageSize = 20

  const load = useCallback(async () => {
    try {
      const res = await getEcCustomers({ search: search || undefined, only_wxid_linked: onlyLinked || undefined, page, page_size: pageSize })
      setItems(res.items); setTotal(res.total)
    } catch (e: any) { onError(errMsg(e)) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, onlyLinked, page])

  useEffect(() => { load() }, [load])

  const openDetail = async (c: EcCustomer) => {
    try {
      setDetail(await getEcCustomer(c.id))
    } catch (e: any) { onError(errMsg(e)) }
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <div className="relative">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-gray-500" />
          <input value={search} onChange={(e) => { setSearch(e.target.value); setPage(1) }} placeholder="昵称/wxid/城市" className={cn(inputCls, 'pl-8 w-52')} />
        </div>
        <label className="flex items-center gap-2 text-sm text-gray-400">
          <input type="checkbox" checked={onlyLinked} onChange={(e) => { setOnlyLinked(e.target.checked); setPage(1) }} />
          仅显示已绑定微信
        </label>
      </div>

      <div className="bg-dark-800 border border-dark-600 rounded-xl overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-gray-500 border-b border-dark-700">
              <th className="px-3 py-2 font-medium">昵称</th>
              <th className="px-3 py-2 font-medium">微信 wxid</th>
              <th className="px-3 py-2 font-medium">城市</th>
              <th className="px-3 py-2 font-medium">来源</th>
              <th className="px-3 py-2 font-medium">会员</th>
              <th className="px-3 py-2 font-medium">标签</th>
              <th className="px-3 py-2 font-medium text-right">累计消费</th>
              <th className="px-3 py-2 font-medium text-right">订单数</th>
            </tr>
          </thead>
          <tbody>
            {items.map((c) => (
              <tr key={c.id} className="border-b border-dark-700/50 hover:bg-dark-700/30 cursor-pointer" onClick={() => openDetail(c)}>
                <td className="px-3 py-2 text-white">{c.nickname || '-'}</td>
                <td className="px-3 py-2 text-gray-400 font-mono text-xs">{c.wxid || <span className="text-gray-600">未绑定</span>}</td>
                <td className="px-3 py-2 text-gray-400">{c.city || '-'}</td>
                <td className="px-3 py-2 text-gray-400">{c.source || '-'}</td>
                <td className="px-3 py-2 text-gray-300">{c.vip_level || '-'}</td>
                <td className="px-3 py-2">
                  <div className="flex flex-wrap gap-1">
                    {(c.tags || []).slice(0, 3).map((t) => (
                      <span key={t} className="px-1.5 py-0.5 text-[10px] rounded bg-dark-600 text-gray-400">{t}</span>
                    ))}
                  </div>
                </td>
                <td className="px-3 py-2 text-right text-accent-primary">{money(c.total_spent)}</td>
                <td className="px-3 py-2 text-right text-gray-300">{c.order_count}</td>
              </tr>
            ))}
            {items.length === 0 && <tr><td colSpan={8} className="px-3 py-10 text-center text-gray-500">暂无客户数据</td></tr>}
          </tbody>
        </table>
      </div>
      <Pagination page={page} pageSize={pageSize} total={total} onPage={setPage} />

      {detail && (
        <Modal title={`客户画像 · ${detail.nickname || ''}`} onClose={() => setDetail(null)} wide>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4 text-sm">
            <div><p className="text-gray-500 text-xs">wxid</p><p className="text-gray-200 font-mono text-xs mt-0.5">{detail.wxid || '未绑定'}</p></div>
            <div><p className="text-gray-500 text-xs">手机</p><p className="text-gray-200 mt-0.5">{detail.phone_masked || '-'}</p></div>
            <div><p className="text-gray-500 text-xs">会员等级</p><p className="text-gray-200 mt-0.5">{detail.vip_level || '-'}</p></div>
            <div><p className="text-gray-500 text-xs">累计消费</p><p className="text-accent-primary mt-0.5">{money(detail.total_spent)}</p></div>
          </div>
          {detail.remark && <p className="text-xs text-gray-500 mb-3">备注：{detail.remark}</p>}
          <h4 className="text-sm text-white font-medium mb-2">最近订单</h4>
          <div className="space-y-1.5">
            {(detail.recent_orders || []).map((o) => (
              <div key={o.id} className="flex items-center justify-between bg-dark-700/50 rounded-lg px-3 py-2 text-xs">
                <span className="text-gray-400 font-mono">{o.order_no}</span>
                <span className="text-gray-400">{o.platform}</span>
                <span className={cn('px-2 py-0.5 rounded-full', ORDER_STATUS_LABELS[o.status]?.color)}>{ORDER_STATUS_LABELS[o.status]?.name || o.status}</span>
                <span className="text-gray-200">{money(o.paid_amount)}</span>
                <span className="text-gray-500">{shortTime(o.ordered_at)}</span>
              </div>
            ))}
            {(detail.recent_orders || []).length === 0 && <p className="text-xs text-gray-500">暂无订单</p>}
          </div>
        </Modal>
      )}
    </div>
  )
}

// ==================== 分页 ====================

function Pagination({ page, pageSize, total, onPage }: {
  page: number; pageSize: number; total: number; onPage: (p: number) => void
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  if (total <= pageSize) return null
  return (
    <div className="flex items-center justify-end gap-2 mt-3 text-sm text-gray-400">
      <span className="text-xs">共 {total} 条 · 第 {page}/{pages} 页</span>
      <button disabled={page <= 1} onClick={() => onPage(page - 1)} className={cn(btnGhost, 'px-2 py-1 text-xs disabled:opacity-40')}>上一页</button>
      <button disabled={page >= pages} onClick={() => onPage(page + 1)} className={cn(btnGhost, 'px-2 py-1 text-xs disabled:opacity-40')}>下一页</button>
    </div>
  )
}
