# -*- coding: utf-8 -*-
"""
电商数据中心数据模型（全新表，ec_ 前缀）
本文件只新建表，不修改任何原有表结构。
客户通过 wxid 与会话(session_id)天然关联；商品素材通过 ec_product_materials
关联回原有 materials 表（仅引用其 id，不改动原表）。
"""
from datetime import datetime

from sqlalchemy import (
    Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer,
    Numeric, String, Text,
)
from sqlalchemy.orm import relationship

from .database import Base

from .chat import JSONB


class EcCustomer(Base):
    """电商客户档案表（wxid 关联微信会话）"""
    __tablename__ = "ec_customers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    wxid = Column(String(100), unique=True, index=True)        # 关联 contacts/session，可空（店铺导入客户）
    nickname = Column(String(200), nullable=False)
    phone_masked = Column(String(30))                          # 脱敏手机号
    city = Column(String(100))
    gender = Column(String(10))                                # male/female/unknown
    source = Column(String(50), default="私域微信")             # 私域微信 / 淘宝 / 京东 / 抖音小店 / WhatsApp
    vip_level = Column(String(20), default="普通")              # 普通/银卡/金卡/钻石
    tags = Column(JSONB, default=[]) # 兴趣标签
    total_spent = Column(Numeric(12, 2), default=0)
    order_count = Column(Integer, default=0)
    remark = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    orders = relationship("EcOrder", back_populates="customer", foreign_keys="EcOrder.customer_id")

    __table_args__ = (
        Index("idx_ec_customer_source", "source"),
        Index("idx_ec_customer_vip", "vip_level"),
    )


class EcProduct(Base):
    """商品/SKU 表"""
    __tablename__ = "ec_products"

    id = Column(Integer, primary_key=True, autoincrement=True)
    sku = Column(String(100), unique=True, nullable=False, index=True)
    name = Column(String(300), nullable=False)
    category = Column(String(50), index=True)                  # 数码/家居/美妆/食品/服饰/母婴
    price = Column(Numeric(12, 2), default=0)
    cost = Column(Numeric(12, 2), default=0)
    stock = Column(Integer, default=0)
    sales_count = Column(Integer, default=0)
    platform = Column(String(50), default="私域商城")           # 淘宝/京东/抖音小店/私域商城/独立站
    shop_name = Column(String(200))
    is_cross_border = Column(Boolean, default=False)           # 是否跨境商品
    hs_code = Column(String(30))                               # 海关编码（跨境）
    description = Column(Text)
    status = Column(String(20), default="on")                  # on/off
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    items = relationship("EcOrderItem", back_populates="product")

    __table_args__ = (
        Index("idx_ec_product_category", "category"),
        Index("idx_ec_product_platform", "platform"),
    )


class EcOrder(Base):
    """订单主表"""
    __tablename__ = "ec_orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_no = Column(String(64), unique=True, nullable=False, index=True)
    platform = Column(String(50), default="私域商城")
    platform_order_no = Column(String(64))                     # 平台原始单号（mock/真实接入均写这里）
    customer_id = Column(Integer, ForeignKey("ec_customers.id"), index=True)
    session_id = Column(String(100), index=True)               # 关联微信会话（私域成交溯源）
    total_amount = Column(Numeric(12, 2), default=0)
    discount_amount = Column(Numeric(12, 2), default=0)
    shipping_fee = Column(Numeric(12, 2), default=0)
    tax_fee = Column(Numeric(12, 2), default=0)                # 跨境税费
    paid_amount = Column(Numeric(12, 2), default=0)
    payment_method = Column(String(30))                        # 微信/支付宝/平台代收
    status = Column(String(30), default="pending_payment", index=True)
    # 状态机: pending_payment/paid/shipped/received/completed/refunding/refunded/cancelled
    courier = Column(String(50))
    tracking_no = Column(String(64))
    is_cross_border = Column(Boolean, default=False)
    customs_status = Column(String(30))                        # 待申报/已申报/已放行/已退税 (跨境)
    invoice_required = Column(Boolean, default=False)
    source = Column(String(30), default="manual")              # manual/shop_sync
    remark = Column(Text)
    ordered_at = Column(DateTime, default=datetime.utcnow)
    paid_at = Column(DateTime)
    shipped_at = Column(DateTime)
    completed_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer = relationship("EcCustomer", back_populates="orders")
    items = relationship("EcOrderItem", back_populates="order", cascade="all, delete-orphan")

    __table_args__ = (
        Index("idx_ec_order_status", "status"),
        Index("idx_ec_order_customer", "customer_id"),
    )


class EcOrderItem(Base):
    """订单明细"""
    __tablename__ = "ec_order_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_id = Column(Integer, ForeignKey("ec_orders.id"), index=True, nullable=False)
    product_id = Column(Integer, ForeignKey("ec_products.id"), index=True)
    sku = Column(String(100))
    product_name = Column(String(300))                         # 下单时快照
    qty = Column(Integer, default=1)
    unit_price = Column(Numeric(12, 2), default=0)

    order = relationship("EcOrder", back_populates="items")
    product = relationship("EcProduct", back_populates="items")


class EcInvoice(Base):
    """发票表"""
    __tablename__ = "ec_invoices"

    id = Column(Integer, primary_key=True, autoincrement=True)
    invoice_no = Column(String(64), unique=True, index=True)   # 开票后生成
    order_id = Column(Integer, ForeignKey("ec_orders.id"), index=True)
    customer_id = Column(Integer, ForeignKey("ec_customers.id"), index=True)
    title = Column(String(200), nullable=False)                # 发票抬头
    tax_no = Column(String(64))                                # 税号（企业抬头必填）
    invoice_type = Column(String(30), default="电子普票")       # 电子普票/增值税专票/纸质普票
    amount = Column(Numeric(12, 2), default=0)
    status = Column(String(20), default="applied", index=True) # applied(待开票)/issued(已开票)/delivered(已交付)/voided(作废)
    applied_at = Column(DateTime, default=datetime.utcnow)
    issued_at = Column(DateTime)
    remark = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

    order = relationship("EcOrder")
    customer = relationship("EcCustomer")


class EcFollowup(Base):
    """跟单管理（含跨境清关节点、售后回访、复购激活）"""
    __tablename__ = "ec_followups"

    id = Column(Integer, primary_key=True, autoincrement=True)
    customer_id = Column(Integer, ForeignKey("ec_customers.id"), index=True)
    order_id = Column(Integer, ForeignKey("ec_orders.id"), index=True)
    stage = Column(String(40), index=True)
    # 阶段: 催付/物流跟踪/清关跟踪/售后回访/好评邀约/复购激活/退款跟进
    title = Column(String(200))
    content = Column(Text)
    assignee = Column(String(50), default="客服小张")
    status = Column(String(20), default="pending", index=True) # pending/processing/done/cancelled
    next_action_at = Column(Date)
    done_at = Column(DateTime)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    customer = relationship("EcCustomer")
    order = relationship("EcOrder")

    __table_args__ = (
        Index("idx_ec_followup_status_stage", "status", "stage"),
    )


class EcAsrTranscript(Base):
    """ASR 语音转写表（微信语音/老板口播/上传录音）"""
    __tablename__ = "ec_asr_transcripts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    source_type = Column(String(30), default="wechat_voice", index=True)
    # wechat_voice(客户语音) / boss_recording(老板口播) / upload(上传)
    raw_chat_id = Column(Integer, index=True)                  # 对应原始语音消息（可空）
    audio_ref = Column(String(300))                            # 语音文件路径或对象key
    speaker = Column(String(100))
    text = Column(Text, nullable=False)
    duration_sec = Column(Float, default=0)
    language = Column(String(20), default="zh")
    engine = Column(String(50), default="mock-whisper-v1")     # 引擎标识，接真实ASR后替换
    pushed_to_kb = Column(Boolean, default=False)              # 是否已入知识库
    kb_article_id = Column(Integer)                            # 生成的知识条目 id
    created_at = Column(DateTime, default=datetime.utcnow)


class EcConnectorJob(Base):
    """连接器任务日志（店铺同步/发抖音/WhatsApp 拉取 均记录于此）"""
    __tablename__ = "ec_connector_jobs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    connector_key = Column(String(60), index=True)             # taobao/jd/douyin_shop/douyin_publish/whatsapp
    action = Column(String(40))                                # sync_orders/sync_products/publish_video/fetch_chats
    mode = Column(String(20), default="mock")                  # mock / live
    status = Column(String(20), default="success")             # running/success/failed
    message = Column(Text)
    items_processed = Column(Integer, default=0)
    payload = Column(JSONB)         # 结果摘要/预览数据
    started_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime)


class EcProductMaterial(Base):
    """商品↔素材 关联表（引用原 materials.id，不改原表）"""
    __tablename__ = "ec_product_materials"

    id = Column(Integer, primary_key=True, autoincrement=True)
    product_id = Column(Integer, ForeignKey("ec_products.id"), index=True, nullable=False)
    material_id = Column(Integer, nullable=False, index=True)  # 指向原 materials 表
    kind = Column(String(30), default="main_image")            # main_image/detail/video/poster
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        Index("idx_ec_pm_unique", "product_id", "material_id", unique=True),
    )
