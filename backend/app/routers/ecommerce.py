# -*- coding: utf-8 -*-
"""
电商数据中心 API：仪表盘 / 商品 / 订单 / 发票 / 跟单 / 客户
全部读写均在 ec_ 前缀的新表上进行，不触碰任何原表结构。
"""
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session as DBSession

from app.models.database import get_db
from app.models.ecommerce import (
    EcCustomer, EcFollowup, EcInvoice, EcOrder, EcOrderItem, EcProduct, EcProductMaterial,
)

router = APIRouter(prefix="/api/ecommerce", tags=["ecommerce"])

ORDER_STATUSES = ["pending_payment", "paid", "shipped", "received", "completed",
                  "refunding", "refunded", "cancelled"]
INVOICE_STATUSES = ["applied", "issued", "delivered", "voided"]
FOLLOWUP_STAGES = ["催付", "物流跟踪", "清关跟踪", "售后回访", "好评邀约", "复购激活", "退款跟进"]


def _dt(v):
    return v.isoformat() if isinstance(v, datetime) else v


def _page_params(page: int, page_size: int):
    page = max(1, page)
    page_size = min(max(1, page_size), 200)
    return page, page_size


# ==================== 序列化 ====================

def customer_dict(c: EcCustomer) -> dict:
    return {
        "id": c.id, "wxid": c.wxid, "nickname": c.nickname, "city": c.city,
        "gender": c.gender, "source": c.source, "vip_level": c.vip_level,
        "tags": c.tags or [], "phone_masked": c.phone_masked,
        "total_spent": float(c.total_spent or 0), "order_count": c.order_count or 0,
        "remark": c.remark, "created_at": _dt(c.created_at),
    }


def product_dict(p: EcProduct) -> dict:
    return {
        "id": p.id, "sku": p.sku, "name": p.name, "category": p.category,
        "price": float(p.price or 0), "cost": float(p.cost or 0),
        "stock": p.stock, "sales_count": p.sales_count, "platform": p.platform,
        "shop_name": p.shop_name, "is_cross_border": p.is_cross_border,
        "hs_code": p.hs_code, "description": p.description, "status": p.status,
        "updated_at": _dt(p.updated_at),
    }


def order_item_dict(i: EcOrderItem) -> dict:
    return {"id": i.id, "sku": i.sku, "product_name": i.product_name,
            "qty": i.qty, "unit_price": float(i.unit_price or 0)}


def order_dict(o: EcOrder, with_items: bool = False) -> dict:
    d = {
        "id": o.id, "order_no": o.order_no, "platform": o.platform,
        "platform_order_no": o.platform_order_no, "customer_id": o.customer_id,
        "customer_name": o.customer.nickname if o.customer else None,
        "session_id": o.session_id,
        "total_amount": float(o.total_amount or 0), "discount_amount": float(o.discount_amount or 0),
        "shipping_fee": float(o.shipping_fee or 0), "tax_fee": float(o.tax_fee or 0),
        "paid_amount": float(o.paid_amount or 0), "payment_method": o.payment_method,
        "status": o.status, "courier": o.courier, "tracking_no": o.tracking_no,
        "is_cross_border": o.is_cross_border, "customs_status": o.customs_status,
        "invoice_required": o.invoice_required, "source": o.source, "remark": o.remark,
        "ordered_at": _dt(o.ordered_at), "paid_at": _dt(o.paid_at),
        "shipped_at": _dt(o.shipped_at), "completed_at": _dt(o.completed_at),
    }
    if with_items:
        d["items"] = [order_item_dict(i) for i in (o.items or [])]
    return d


def invoice_dict(v: EcInvoice) -> dict:
    return {
        "id": v.id, "invoice_no": v.invoice_no, "order_id": v.order_id,
        "order_no": v.order.order_no if v.order else None,
        "customer_id": v.customer_id,
        "customer_name": v.customer.nickname if v.customer else None,
        "title": v.title, "tax_no": v.tax_no, "invoice_type": v.invoice_type,
        "amount": float(v.amount or 0), "status": v.status,
        "applied_at": _dt(v.applied_at), "issued_at": _dt(v.issued_at), "remark": v.remark,
    }


def followup_dict(f: EcFollowup) -> dict:
    return {
        "id": f.id, "customer_id": f.customer_id,
        "customer_name": f.customer.nickname if f.customer else None,
        "order_id": f.order_id, "order_no": f.order.order_no if f.order else None,
        "stage": f.stage, "title": f.title, "content": f.content,
        "assignee": f.assignee, "status": f.status,
        "next_action_at": f.next_action_at.isoformat() if f.next_action_at else None,
        "done_at": _dt(f.done_at), "created_at": _dt(f.created_at),
    }


# ==================== 仪表盘 ====================

@router.get("/dashboard")
def dashboard(db: DBSession = Depends(get_db)):
    gmv = db.query(func.coalesce(func.sum(EcOrder.paid_amount), 0)).scalar()
    week_ago = datetime.now() - timedelta(days=7)
    gmv_7d = db.query(func.coalesce(func.sum(EcOrder.paid_amount), 0)).filter(
        EcOrder.paid_at >= week_ago).scalar()
    status_rows = dict(db.query(EcOrder.status, func.count(EcOrder.id)).group_by(EcOrder.status).all())
    open_followups = db.query(func.count(EcFollowup.id)).filter(
        EcFollowup.status.in_(["pending", "processing"])).scalar()
    overdue = db.query(func.count(EcFollowup.id)).filter(
        EcFollowup.status.in_(["pending", "processing"]),
        EcFollowup.next_action_at < datetime.now().date()).scalar()
    pending_invoices = db.query(func.count(EcInvoice.id)).filter(EcInvoice.status == "applied").scalar()
    cross_orders = db.query(func.count(EcOrder.id)).filter(EcOrder.is_cross_border == True).scalar()  # noqa: E712
    total_orders = db.query(func.count(EcOrder.id)).scalar()
    refund_cnt = db.query(func.count(EcOrder.id)).filter(
        EcOrder.status.in_(["refunding", "refunded"])).scalar()
    return {
        "gmv_total": float(gmv or 0), "gmv_7d": float(gmv_7d or 0),
        "orders_total": total_orders, "order_status": status_rows,
        "products_on": db.query(func.count(EcProduct.id)).filter(EcProduct.status == "on").scalar(),
        "customers": db.query(func.count(EcCustomer.id)).scalar(),
        "wxid_linked_customers": db.query(func.count(EcCustomer.id)).filter(EcCustomer.wxid != None).scalar(),  # noqa: E711
        "followups_open": open_followups, "followups_overdue": overdue,
        "invoices_pending": pending_invoices,
        "cross_border_orders": cross_orders,
        "cross_border_ratio": round((cross_orders / total_orders), 3) if total_orders else 0,
        "refund_ratio": round((refund_cnt / total_orders), 3) if total_orders else 0,
    }


# ==================== 商品 ====================

class ProductCreate(BaseModel):
    sku: str
    name: str
    category: str = "数码家电"
    price: float = 0
    cost: float = 0
    stock: int = 0
    platform: str = "私域商城"
    shop_name: Optional[str] = None
    is_cross_border: bool = False
    hs_code: Optional[str] = None
    description: Optional[str] = None
    status: str = "on"


class ProductUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    price: Optional[float] = None
    cost: Optional[float] = None
    stock: Optional[int] = None
    platform: Optional[str] = None
    shop_name: Optional[str] = None
    is_cross_border: Optional[bool] = None
    hs_code: Optional[str] = None
    description: Optional[str] = None
    status: Optional[str] = None


class ProductMaterialLink(BaseModel):
    material_id: int
    kind: str = "main_image"   # main_image/detail/video/poster


@router.get("/products")
def list_products(
    search: Optional[str] = None,
    category: Optional[str] = None,
    platform: Optional[str] = None,
    status: Optional[str] = None,
    cross_border: Optional[bool] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: DBSession = Depends(get_db),
):
    q = db.query(EcProduct)
    if search:
        like = f"%{search}%"
        q = q.filter(or_(EcProduct.name.like(like), EcProduct.sku.like(like), EcProduct.description.like(like)))
    if category:
        q = q.filter(EcProduct.category == category)
    if platform:
        q = q.filter(EcProduct.platform == platform)
    if status:
        q = q.filter(EcProduct.status == status)
    if cross_border is not None:
        q = q.filter(EcProduct.is_cross_border == cross_border)
    total = q.count()
    page, page_size = _page_params(page, page_size)
    rows = q.order_by(desc(EcProduct.id)).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [product_dict(p) for p in rows], "total": total,
            "page": page, "page_size": page_size}


@router.get("/products/facets")
def product_facets(db: DBSession = Depends(get_db)):
    cats = [r[0] for r in db.query(EcProduct.category).distinct().all() if r[0]]
    plats = [r[0] for r in db.query(EcProduct.platform).distinct().all() if r[0]]
    return {"categories": cats, "platforms": plats}


@router.post("/products", status_code=201)
def create_product(body: ProductCreate, db: DBSession = Depends(get_db)):
    if db.query(EcProduct).filter(EcProduct.sku == body.sku).first():
        raise HTTPException(400, f"SKU 已存在: {body.sku}")
    p = EcProduct(**body.model_dump())
    db.add(p); db.commit(); db.refresh(p)
    return product_dict(p)


@router.put("/products/{pid}")
def update_product(pid: int, body: ProductUpdate, db: DBSession = Depends(get_db)):
    p = db.query(EcProduct).get(pid)
    if not p:
        raise HTTPException(404, "商品不存在")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(p, k, v)
    db.commit(); db.refresh(p)
    return product_dict(p)


@router.delete("/products/{pid}")
def delete_product(pid: int, db: DBSession = Depends(get_db)):
    p = db.query(EcProduct).get(pid)
    if not p:
        raise HTTPException(404, "商品不存在")
    if db.query(func.count(EcOrderItem.id)).filter(EcOrderItem.product_id == pid).scalar():
        # 不物理删除有订单的商品，只下架
        p.status = "off"; db.commit()
        return {"ok": True, "note": "商品已有订单，改为下架(status=off)"}
    db.query(EcProductMaterial).filter(EcProductMaterial.product_id == pid).delete()
    db.delete(p); db.commit()
    return {"ok": True}


@router.get("/products/{pid}/materials")
def product_materials(pid: int, db: DBSession = Depends(get_db)):
    rows = db.query(EcProductMaterial).filter(EcProductMaterial.product_id == pid).all()
    return {"items": [{"id": r.id, "material_id": r.material_id, "kind": r.kind} for r in rows]}


@router.post("/products/{pid}/materials", status_code=201)
def link_material(pid: int, body: ProductMaterialLink, db: DBSession = Depends(get_db)):
    from app.models.chat import Material
    if not db.query(EcProduct).get(pid):
        raise HTTPException(404, "商品不存在")
    if not db.query(Material).get(body.material_id):
        raise HTTPException(404, f"素材不存在: {body.material_id}")
    exist = db.query(EcProductMaterial).filter(
        EcProductMaterial.product_id == pid,
        EcProductMaterial.material_id == body.material_id).first()
    if exist:
        return {"ok": True, "id": exist.id, "note": "已存在关联"}
    r = EcProductMaterial(product_id=pid, material_id=body.material_id, kind=body.kind)
    db.add(r); db.commit(); db.refresh(r)
    return {"ok": True, "id": r.id}


@router.delete("/product-materials/{link_id}")
def unlink_material(link_id: int, db: DBSession = Depends(get_db)):
    r = db.query(EcProductMaterial).get(link_id)
    if not r:
        raise HTTPException(404, "关联不存在")
    db.delete(r); db.commit()
    return {"ok": True}


# ==================== 订单 ====================

class OrderItemIn(BaseModel):
    product_id: int
    qty: int = 1


class OrderCreate(BaseModel):
    customer_id: int
    items: List[OrderItemIn]
    platform: str = "私域商城"
    payment_method: str = "微信支付"
    discount_amount: float = 0
    invoice_required: bool = False
    remark: Optional[str] = None


class ShipRequest(BaseModel):
    courier: str = "顺丰速运"
    tracking_no: Optional[str] = None
    customs_status: Optional[str] = None


class OrderStatusUpdate(BaseModel):
    status: str


@router.get("/orders")
def list_orders(
    status: Optional[str] = None,
    platform: Optional[str] = None,
    customer_id: Optional[int] = None,
    search: Optional[str] = None,
    cross_border: Optional[bool] = None,
    start: Optional[str] = None, end: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    db: DBSession = Depends(get_db),
):
    q = db.query(EcOrder)
    if status:
        q = q.filter(EcOrder.status == status)
    if platform:
        q = q.filter(EcOrder.platform == platform)
    if customer_id:
        q = q.filter(EcOrder.customer_id == customer_id)
    if cross_border is not None:
        q = q.filter(EcOrder.is_cross_border == cross_border)
    if search:
        like = f"%{search}%"
        q = q.filter(or_(EcOrder.order_no.like(like), EcOrder.platform_order_no.like(like),
                         EcOrder.tracking_no.like(like)))
    if start:
        q = q.filter(EcOrder.ordered_at >= datetime.fromisoformat(start))
    if end:
        q = q.filter(EcOrder.ordered_at <= datetime.fromisoformat(end))
    total = q.count()
    paid_sum = q.with_entities(func.coalesce(func.sum(EcOrder.paid_amount), 0)).scalar()
    page, page_size = _page_params(page, page_size)
    rows = q.order_by(desc(EcOrder.ordered_at)).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [order_dict(o) for o in rows], "total": total, "filtered_amount_sum": float(paid_sum or 0),
            "page": page, "page_size": page_size, "statuses": ORDER_STATUSES}


@router.get("/orders/{oid}")
def get_order(oid: int, db: DBSession = Depends(get_db)):
    o = db.query(EcOrder).get(oid)
    if not o:
        raise HTTPException(404, "订单不存在")
    return order_dict(o, with_items=True)


@router.post("/orders", status_code=201)
def create_order(body: OrderCreate, db: DBSession = Depends(get_db)):
    c = db.query(EcCustomer).get(body.customer_id)
    if not c:
        raise HTTPException(404, "客户不存在")
    if not body.items:
        raise HTTPException(400, "至少选择一个商品")
    total, cross = 0.0, False
    order = EcOrder(
        order_no=f"MAN{datetime.now():%y%m%d%H%M%S}{c.id % 100:02d}",
        platform=body.platform, customer_id=c.id, session_id=c.wxid,
        payment_method=body.payment_method, discount_amount=body.discount_amount,
        status="pending_payment", invoice_required=body.invoice_required,
        source="manual", remark=body.remark, ordered_at=datetime.now(),
    )
    for it in body.items:
        p = db.query(EcProduct).get(it.product_id)
        if not p:
            raise HTTPException(404, f"商品不存在: {it.product_id}")
        if it.qty <= 0:
            raise HTTPException(400, "数量必须大于 0")
        order.items.append(EcOrderItem(product_id=p.id, sku=p.sku, product_name=p.name,
                                       qty=it.qty, unit_price=p.price))
        total += float(p.price) * it.qty
        cross = cross or p.is_cross_border
    order.total_amount = round(total, 2)
    order.is_cross_border = cross
    if cross:
        order.tax_fee = round(total * 0.091, 2)
        order.customs_status = "待申报"
    db.add(order); db.commit(); db.refresh(order)
    return order_dict(order, with_items=True)


@router.put("/orders/{oid}/status")
def update_order_status(oid: int, body: OrderStatusUpdate, db: DBSession = Depends(get_db)):
    o = db.query(EcOrder).get(oid)
    if not o:
        raise HTTPException(404, "订单不存在")
    if body.status not in ORDER_STATUSES:
        raise HTTPException(400, f"非法状态，可选: {ORDER_STATUSES}")
    now = datetime.now()
    o.status = body.status
    if body.status == "paid" and not o.paid_at:
        o.paid_at = now
        o.paid_amount = round(float(o.total_amount or 0) - float(o.discount_amount or 0)
                              + float(o.shipping_fee or 0) + float(o.tax_fee or 0), 2)
    elif body.status == "shipped" and not o.shipped_at:
        o.shipped_at = now
    elif body.status in ("received", "completed"):
        o.completed_at = now
    db.commit(); db.refresh(o)
    return order_dict(o)


@router.post("/orders/{oid}/ship")
def ship_order(oid: int, body: ShipRequest, db: DBSession = Depends(get_db)):
    o = db.query(EcOrder).get(oid)
    if not o:
        raise HTTPException(404, "订单不存在")
    if o.status not in ("paid",):
        raise HTTPException(400, "仅已支付订单可发货")
    o.courier = body.courier
    o.tracking_no = body.tracking_no or f"SF{datetime.now():%Y%m%d}{o.id % 1000:03d}"
    o.shipped_at = datetime.now()
    o.status = "shipped"
    if o.is_cross_border:
        o.customs_status = body.customs_status or "已申报"
    db.commit(); db.refresh(o)
    return order_dict(o)


# ==================== 发票 ====================

class InvoiceApply(BaseModel):
    order_id: int
    title: Optional[str] = None
    tax_no: Optional[str] = None
    invoice_type: str = "电子普票"
    amount: Optional[float] = None


class InvoiceStatusUpdate(BaseModel):
    status: str


@router.get("/invoices")
def list_invoices(
    status: Optional[str] = None, invoice_type: Optional[str] = None,
    search: Optional[str] = None,
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200),
    db: DBSession = Depends(get_db),
):
    q = db.query(EcInvoice)
    if status:
        q = q.filter(EcInvoice.status == status)
    if invoice_type:
        q = q.filter(EcInvoice.invoice_type == invoice_type)
    if search:
        like = f"%{search}%"
        q = q.filter(or_(EcInvoice.title.like(like), EcInvoice.invoice_no.like(like)))
    total = q.count()
    page, page_size = _page_params(page, page_size)
    rows = q.order_by(desc(EcInvoice.id)).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [invoice_dict(v) for v in rows], "total": total,
            "page": page, "page_size": page_size, "statuses": INVOICE_STATUSES}


@router.post("/invoices", status_code=201)
def apply_invoice(body: InvoiceApply, db: DBSession = Depends(get_db)):
    o = db.query(EcOrder).get(body.order_id)
    if not o:
        raise HTTPException(404, "订单不存在")
    if db.query(EcInvoice).filter(EcInvoice.order_id == o.id,
                                  EcInvoice.status != "voided").first():
        raise HTTPException(400, "该订单已存在发票申请")
    c = o.customer
    v = EcInvoice(
        order_id=o.id, customer_id=o.customer_id,
        title=body.title or (c.nickname if c else "个人"),
        tax_no=body.tax_no, invoice_type=body.invoice_type,
        amount=body.amount or (o.paid_amount or o.total_amount),
        status="applied",
    )
    o.invoice_required = True
    db.add(v); db.commit(); db.refresh(v)
    return invoice_dict(v)


@router.post("/invoices/{vid}/issue")
def issue_invoice(vid: int, db: DBSession = Depends(get_db)):
    v = db.query(EcInvoice).get(vid)
    if not v:
        raise HTTPException(404, "发票不存在")
    if v.status != "applied":
        raise HTTPException(400, "仅待开票状态可开具")
    if v.invoice_type == "增值税专票" and not v.tax_no:
        raise HTTPException(400, "专票必须填写税号")
    v.invoice_no = f"INV{datetime.now():%Y%m%d}{v.id:06d}"
    v.status = "issued"; v.issued_at = datetime.now()
    db.commit(); db.refresh(v)
    return invoice_dict(v)


@router.put("/invoices/{vid}/status")
def update_invoice_status(vid: int, body: InvoiceStatusUpdate, db: DBSession = Depends(get_db)):
    v = db.query(EcInvoice).get(vid)
    if not v:
        raise HTTPException(404, "发票不存在")
    if body.status not in INVOICE_STATUSES:
        raise HTTPException(400, f"非法状态，可选: {INVOICE_STATUSES}")
    v.status = body.status
    db.commit(); db.refresh(v)
    return invoice_dict(v)


# ==================== 跟单 ====================

class FollowupCreate(BaseModel):
    customer_id: int
    order_id: Optional[int] = None
    stage: str = "售后回访"
    title: Optional[str] = None
    content: Optional[str] = None
    assignee: str = "客服小张"
    next_action_at: Optional[str] = None  # YYYY-MM-DD


class FollowupUpdate(BaseModel):
    stage: Optional[str] = None
    title: Optional[str] = None
    content: Optional[str] = None
    assignee: Optional[str] = None
    status: Optional[str] = None
    next_action_at: Optional[str] = None


@router.get("/followups")
def list_followups(
    status: Optional[str] = None, stage: Optional[str] = None,
    assignee: Optional[str] = None,
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200),
    db: DBSession = Depends(get_db),
):
    q = db.query(EcFollowup)
    if status:
        q = q.filter(EcFollowup.status == status)
    if stage:
        q = q.filter(EcFollowup.stage == stage)
    if assignee:
        q = q.filter(EcFollowup.assignee == assignee)
    total = q.count()
    page, page_size = _page_params(page, page_size)
    rows = q.order_by(
        desc(EcFollowup.status == "done"), desc(EcFollowup.id)
    ).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [followup_dict(f) for f in rows], "total": total,
            "page": page, "page_size": page_size,
            "stages": FOLLOWUP_STAGES}


@router.post("/followups", status_code=201)
def create_followup(body: FollowupCreate, db: DBSession = Depends(get_db)):
    if not db.query(EcCustomer).get(body.customer_id):
        raise HTTPException(404, "客户不存在")
    if body.order_id and not db.query(EcOrder).get(body.order_id):
        raise HTTPException(404, "订单不存在")
    f = EcFollowup(
        customer_id=body.customer_id, order_id=body.order_id,
        stage=body.stage, title=body.title or f"{body.stage}任务",
        content=body.content, assignee=body.assignee,
        next_action_at=datetime.fromisoformat(body.next_action_at).date() if body.next_action_at else None,
    )
    db.add(f); db.commit(); db.refresh(f)
    return followup_dict(f)


@router.put("/followups/{fid}")
def update_followup(fid: int, body: FollowupUpdate, db: DBSession = Depends(get_db)):
    f = db.query(EcFollowup).get(fid)
    if not f:
        raise HTTPException(404, "跟单任务不存在")
    data = body.model_dump(exclude_none=True)
    if "next_action_at" in data:
        f.next_action_at = datetime.fromisoformat(data.pop("next_action_at")).date()
    for k, v in data.items():
        setattr(f, k, v)
    if body.status == "done" and not f.done_at:
        f.done_at = datetime.now()
    db.commit(); db.refresh(f)
    return followup_dict(f)


# ==================== 客户 ====================

@router.get("/customers")
def list_customers(
    search: Optional[str] = None, source: Optional[str] = None,
    only_wxid_linked: bool = False,
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=200),
    db: DBSession = Depends(get_db),
):
    q = db.query(EcCustomer)
    if search:
        like = f"%{search}%"
        q = q.filter(or_(EcCustomer.nickname.like(like), EcCustomer.wxid.like(like),
                         EcCustomer.city.like(like)))
    if source:
        q = q.filter(EcCustomer.source == source)
    if only_wxid_linked:
        q = q.filter(EcCustomer.wxid != None)  # noqa: E711
    total = q.count()
    page, page_size = _page_params(page, page_size)
    rows = q.order_by(desc(EcCustomer.total_spent)).offset((page - 1) * page_size).limit(page_size).all()
    return {"items": [customer_dict(c) for c in rows], "total": total,
            "page": page, "page_size": page_size}


@router.get("/customers/{cid}")
def get_customer(cid: int, db: DBSession = Depends(get_db)):
    c = db.query(EcCustomer).get(cid)
    if not c:
        raise HTTPException(404, "客户不存在")
    orders = db.query(EcOrder).filter(EcOrder.customer_id == cid).order_by(
        desc(EcOrder.ordered_at)).limit(10).all()
    d = customer_dict(c)
    d["recent_orders"] = [order_dict(o) for o in orders]
    return d


@router.get("/customers/by-wxid/{wxid}")
def customer_by_wxid(wxid: str, db: DBSession = Depends(get_db)):
    """按微信 wxid 查客户画像（聊天页联查订单用）"""
    c = db.query(EcCustomer).filter(EcCustomer.wxid == wxid).first()
    if not c:
        return {"found": False, "wxid": wxid}
    orders = db.query(EcOrder).filter(EcOrder.customer_id == c.id).order_by(
        desc(EcOrder.ordered_at)).limit(5).all()
    d = customer_dict(c)
    d["found"] = True
    d["recent_orders"] = [order_dict(o) for o in orders]
    return d
