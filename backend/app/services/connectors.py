# -*- coding: utf-8 -*-
"""
电商平台连接器（数据接入抽象层）

设计目标：
- 当前阶段全部为 Mock 实现：无密钥也能完整跑通"同步店铺→订单/客户/发票/跟单"的演示闭环；
- 保留真实接入入口：BaseConnector 定义了与真实开放平台一一对应的方法签名，
  .env 里配好对应密钥后 mode 自动变为 live，届时只需替换 Live* 类中的 TODO 实现，
  调用方（routers/ecommerce、前端连接器中心）完全不用改。

真实实现参考：
- 淘宝/天猫 TOP API:  https://open.taobao.com   (orders.incrementGet / products.incrementGet)
- 京东 JOS:          https://open.jd.com       (order.searchOrders 3.0)
- 抖店开放平台:       https://op.jinritemai.com (order_list / product_list)
- 抖音内容发布:       https://developer.open-douyin.com (video/create)
- WhatsApp Cloud API: https://developers.facebook.com/docs/whatsapp/cloud-api
"""
import hashlib
import random
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlalchemy.orm import Session as DBSession

from app.config import get_settings
from app.models.chat import Session
from app.models.ecommerce import (
    EcConnectorJob, EcCustomer, EcFollowup, EcInvoice, EcOrder, EcOrderItem, EcProduct,
)

settings = get_settings()


class ConnectorNotConfigured(Exception):
    pass


class BaseConnector:
    key = "base"
    name = "连接器"
    kind = "shop"                 # shop(店铺订单) / publish(内容发布) / chat(聊天导入)
    config_env: list[str] = []    # 依赖的配置项名（全部非空即视为 live）
    api_docs = ""

    def __init__(self):
        self._s = get_settings()

    @property
    def configured(self) -> bool:
        return all(getattr(self._s, k, "") for k in self.config_env)

    @property
    def mode(self) -> str:
        return "live" if self.configured else "mock"

    def describe(self) -> dict:
        return {
            "key": self.key, "name": self.name, "kind": self.kind,
            "mode": self.mode, "configured": self.configured,
            "config_env": self.config_env, "api_docs": self.api_docs,
            "capabilities": self.capabilities(),
        }

    def capabilities(self) -> list[str]:
        return []

    # ---- 子类按需实现 ----
    def sync_products(self, db: DBSession) -> dict:
        raise NotImplementedError

    def sync_orders(self, db: DBSession) -> dict:
        raise NotImplementedError

    def publish_video(self, db: DBSession, title: str, topic: str = "") -> dict:
        raise NotImplementedError

    def fetch_chats(self, db: DBSession, since_days: int = 7) -> dict:
        raise NotImplementedError

    def _live_guard(self, what: str):
        """live 模式下但真实实现尚未完成时的统一出口，明确告知接入点。"""
        raise ConnectorNotConfigured(
            f"[{self.name}] 已检测到密钥({', '.join(self.config_env)})，"
            f"但真实 {what} 实现尚未接入。请在 services/connectors.py 的 {self.__class__.__name__} 中"
            f"按 {self.api_docs or '对应开放平台'} 的接口文档补全。当前可清空 .env 密钥回退 Mock。"
        )


# ======================================================================
# Mock 商品目录（首次同步时自动播种到 ec_products）
# ======================================================================
MOCK_CATALOG = [
    # sku, name, category, price, cost, is_cross_border, hs_code
    ("SKU-1001", "AI扫地机器人 X9 自清洁版", "数码家电", 2499, 1580, False, None),
    ("SKU-1002", "便携高速吹风机 Pro", "数码家电", 399, 190, False, None),
    ("SKU-1003", "智能体脂秤 S3", "数码家电", 129, 52, False, None),
    ("SKU-2001", "氨基酸洁面乳 120ml", "美妆个护", 89, 28, False, None),
    ("SKU-2002", "烟酰胺精华原液 30ml", "美妆个护", 169, 55, True, "3304.99"),
    ("SKU-2003", "日本进口花王蒸汽眼罩 12片", "美妆个护", 79, 41, True, "6307.90"),
    ("SKU-3001", "挪威三文鱼冻鲜 500g*2", "食品生鲜", 199, 128, True, "0304.74"),
    ("SKU-3002", "云南冻干咖啡 20颗装", "食品生鲜", 99, 36, False, None),
    ("SKU-3003", "澳洲进口全脂奶粉 1kg", "食品生鲜", 139, 82, True, "0402.21"),
    ("SKU-4001", "纯棉重磅T恤 三件套", "服饰鞋包", 149, 58, False, None),
    ("SKU-4002", "户外冲锋衣 三合一", "服饰鞋包", 599, 260, False, None),
    ("SKU-4003", "韩国联名帆布包", "服饰鞋包", 129, 49, True, "4202.92"),
    ("SKU-5001", "婴儿恒温睡袋 分腿款", "母婴", 219, 95, False, None),
    ("SKU-5002", "德国米粉 婴幼儿辅食", "母婴", 119, 68, True, "1901.10"),
    ("SKU-6001", "人体工学椅 E300", "家居家装", 899, 470, False, None),
    ("SKU-6002", "全光谱护眼台灯", "家居家装", 299, 130, False, None),
    ("SKU-6003", "香薰蜡烛礼盒装", "家居家装", 159, 45, False, None),
    ("SKU-7001", "宠物自动喂食器", "宠物", 329, 155, False, None),
    ("SKU-7002", "猫用冻干零食 混合装", "宠物", 89, 34, False, None),
    ("SKU-8001", "机械键盘 87键 热插拔", "数码家电", 349, 160, False, None),
]

MOCK_CUSTOMER_POOL = [
    ("上海", "female"), ("杭州", "female"), ("北京", "male"), ("深圳", "male"),
    ("广州", "female"), ("成都", "male"), ("武汉", "female"), ("南京", "male"),
    ("苏州", "female"), ("长沙", "male"), ("重庆", "female"), ("西安", "male"),
    ("天津", "female"), ("合肥", "male"), ("青岛", "female"), ("郑州", "male"),
]
SURNAMES = list("赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜")
GIVEN = ["雨欣", "浩然", "子涵", "思远", "梦琪", "俊杰", "佳怡", "志强", "欣怡", "泽宇",
         "语嫣", "博文", "若曦", "天宇", "诗涵", "国栋", "雅静", "嘉豪", "曼宁", "立诚"]


def _rng(connector_key: str, salt: str = "") -> random.Random:
    """按 天+连接器 派生随机种子，让 Mock 结果在当天内可复现，又不显得死板。"""
    seed_str = f"{connector_key}-{datetime.now():%Y%m%d}-{salt}"
    return random.Random(int(hashlib.md5(seed_str.encode()).hexdigest()[:12], 16))


def ensure_product_catalog(db: DBSession) -> int:
    """商品目录为空时播种（Mock 店铺同步的前置）。返回新增数量。"""
    existing = db.query(func.count(EcProduct.id)).scalar() or 0
    if existing:
        return 0
    for sku, name, cat, price, cost, cb, hs in MOCK_CATALOG:
        db.add(EcProduct(
            sku=sku, name=name, category=cat, price=price, cost=cost,
            stock=random.randint(50, 800), platform="私域商城",
            shop_name="自营商城", is_cross_border=cb, hs_code=hs,
            description=f"{name}——演示商品目录（连接器 Mock 播种）",
        ))
    db.flush()
    return len(MOCK_CATALOG)


class MockShopMixin:
    """店铺类连接器共享的 Mock 逻辑：同步商品 / 同步订单（生成客户+订单+发票+跟单）"""

    order_prefix = "MOCK"

    def sync_products(self, db: DBSession) -> dict:
        if self.mode == "live":
            self._live_guard("商品增量同步(products.incrementGet)")
        added = ensure_product_catalog(db)
        total = db.query(func.count(EcProduct.id)).scalar() or 0
        return {
            "message": f"Mock 商品同步完成：本次新增 {added}，目录共 {total} 个 SKU（真实接入后改为拉取平台增量）",
            "items_processed": added,
            "preview": [{"sku": p.sku, "name": p.name, "price": float(p.price or 0)}
                        for p in db.query(EcProduct).limit(5).all()],
        }

    def _get_or_create_customer(self, db: DBSession, rng: random.Random) -> EcCustomer:
        customers = db.query(EcCustomer).all()
        # 优先复用已有客户（其中一部分绑定 wxid，可实现 聊天↔订单 关联）
        if customers and rng.random() < 0.55:
            return rng.choice(customers)
        # 尝试关联一个真实微信会话，让"客户↔私聊记录"能点开
        sessions = db.query(Session).order_by(func.random()).limit(30).all()
        wxid = rng.choice(sessions).session_id if sessions and rng.random() < 0.5 else None
        city, gender = rng.choice(MOCK_CUSTOMER_POOL)
        name = rng.choice(SURNAMES) + rng.choice(GIVEN)
        c = EcCustomer(
            wxid=wxid, nickname=name, city=city, gender=gender,
            source=self.name, vip_level=rng.choice(["普通", "普通", "银卡", "金卡", "钻石"]),
            phone_masked=f"1{rng.choice('3579')}{rng.randint(0,9)}****{rng.randint(1000,9999)}",
            tags=rng.sample(["价格敏感", "品质导向", "回头客", "新客", "促销订阅", "跨境偏好", "母婴人群"], k=rng.randint(1, 3)),
            remark="Mock 同步客户（真实接入后来自平台订单买家信息）",
        )
        db.add(c)
        db.flush()
        return c

    def sync_orders(self, db: DBSession) -> dict:
        if self.mode == "live":
            self._live_guard("订单增量同步(orders.incrementGet)")
        ensure_product_catalog(db)
        products = db.query(EcProduct).all()
        if not products:
            return {"message": "商品目录为空，先执行一次 sync_products", "items_processed": 0, "preview": []}

        rng = _rng(self.key)
        batch = min(settings.shop_sync_batch_size, rng.randint(5, 15))
        status_choices = ["paid"] * 4 + ["shipped"] * 2 + ["completed"] * 3 + ["pending_payment", "refunding"]
        couriers = ["顺丰速运", "中通快递", "圆通速递", "京东物流", "德邦快递"]
        today = datetime.now()
        created, previews = 0, []

        for _ in range(batch):
            customer = self._get_or_create_customer(db, rng)
            n_items = rng.randint(1, 3)
            chosen = rng.sample(products, k=min(n_items, len(products)))
            discount = round(rng.choice([0, 0, 0, 20, 50, 100]), 2)
            total = sum(float(p.price) for p in chosen)
            shipping = round(rng.choice([0, 0, 6, 12]), 2)
            cross = any(p.is_cross_border for p in chosen) and rng.random() < 0.8
            tax = round(total * 0.091, 2) if cross else 0
            status = rng.choice(status_choices)
            ordered = today - timedelta(days=rng.randint(0, 20), hours=rng.randint(0, 23))
            paid_at = ordered + timedelta(minutes=rng.randint(1, 240)) if status != "pending_payment" else None
            shipped_at = paid_at + timedelta(hours=rng.randint(6, 72)) if status in ("shipped", "completed") else None
            completed_at = shipped_at + timedelta(days=rng.randint(1, 6)) if status == "completed" else None
            suffix = rng.randint(100000, 999999)
            order = EcOrder(
                order_no=f"{self.order_prefix}{today:%y%m%d}{suffix}",
                platform=self.name.split("店铺")[0] if "店铺" in self.name else self.name,
                platform_order_no=f"{self.order_prefix}P{rng.randint(10**14, 10**15-1)}",
                customer_id=customer.id,
                session_id=customer.wxid,
                total_amount=round(total, 2), discount_amount=discount,
                shipping_fee=shipping, tax_fee=tax,
                paid_amount=round(total - discount + shipping + tax, 2) if paid_at else 0,
                payment_method=rng.choice(["微信支付", "支付宝", "平台代收", "银行卡"]),
                status=status,
                courier=rng.choice(couriers) if shipped_at else None,
                tracking_no=(f"SF{rng.randint(10**11, 10**12-1)}" if shipped_at else None),
                is_cross_border=cross,
                customs_status=(rng.choice(["待申报", "已申报", "已放行"]) if cross and shipped_at else
                                ("待申报" if cross else None)),
                invoice_required=rng.random() < 0.25,
                source="shop_sync",
                remark=f"Mock 同步自 {self.name}（真实接入后为平台原始订单）",
                ordered_at=ordered, paid_at=paid_at, shipped_at=shipped_at, completed_at=completed_at,
            )
            for p in chosen:
                order.items.append(EcOrderItem(
                    product_id=p.id, sku=p.sku, product_name=p.name,
                    qty=rng.randint(1, 2), unit_price=p.price,
                ))
            db.add(order)
            db.flush()
            created += 1

            # 同步客户的累计消费
            customer.order_count = (customer.order_count or 0) + 1
            customer.total_spent = float(customer.total_spent or 0) + float(order.paid_amount or 0)

            # 需要发票的订单 → 自动建一条待开发票申请
            if order.invoice_required:
                db.add(EcInvoice(
                    order_id=order.id, customer_id=customer.id,
                    title=customer.nickname if rng.random() < 0.6 else f"{customer.nickname}科技有限公司",
                    tax_no=None if rng.random() < 0.6 else f"91{rng.randint(10**14, 10**15-1)}XY",
                    invoice_type=rng.choice(["电子普票", "电子普票", "增值税专票"]),
                    amount=order.paid_amount or order.total_amount,
                    status="applied", applied_at=order.paid_at or ordered,
                    remark="随订单同步自动生成（Mock）",
                ))

            # 物流/清关中的跨境订单 → 自动生成跟单任务
            if order.is_cross_border and order.customs_status in ("待申报", "已申报"):
                db.add(EcFollowup(
                    customer_id=customer.id, order_id=order.id, stage="清关跟踪",
                    title=f"订单 {order.order_no} 清关跟进",
                    content="跨境包裹清关中，需在放行后同步物流单号给客户。",
                    status="pending", next_action_at=(today + timedelta(days=1)).date(),
                    assignee="关务小李",
                ))
            elif shipped_at and status == "shipped":
                db.add(EcFollowup(
                    customer_id=customer.id, order_id=order.id, stage="物流跟踪",
                    title=f"订单 {order.order_no} 在途关注",
                    content="提醒客户收货，签收后 24h 内发起好评邀约。",
                    status="pending", next_action_at=(today + timedelta(days=2)).date(),
                    assignee="客服小张",
                ))

            if len(previews) < 8:
                previews.append({
                    "order_no": order.order_no, "customer": customer.nickname,
                    "amount": float(order.paid_amount or order.total_amount or 0), "status": status,
                })

        db.commit()
        return {
            "message": f"Mock 订单同步完成：新建 {created} 条（含发票申请与跟单任务）。真实接入后此处调用平台订单增量接口",
            "items_processed": created,
            "preview": previews,
        }


class MockTaobaoConnector(MockShopMixin, BaseConnector):
    key = "taobao"; name = "淘宝店铺"; kind = "shop"; order_prefix = "TB"
    config_env = ["taobao_app_key", "taobao_app_secret", "taobao_session_key"]
    api_docs = "https://open.taobao.com (taobao.trades.sold.increment.get)"

    def capabilities(self):
        return ["sync_products", "sync_orders"]


class TaobaoLiveConnector(MockTaobaoConnector):
    """真实实现占位：配置密钥后启用。TODO: 用 top-sdk-python 完成 _live 方法。"""
    def sync_orders(self, db):  # pragma: no cover
        self._live_guard("订单增量同步(taobao.trades.sold.increment.get)")

    def sync_products(self, db):  # pragma: no cover
        self._live_guard("商品增量同步(taobao.items.increment.get)")


class MockJdConnector(MockShopMixin, BaseConnector):
    key = "jd"; name = "京东店铺"; kind = "shop"; order_prefix = "JD"
    config_env = ["jd_app_key", "jd_app_secret"]
    api_docs = "https://open.jd.com (order.searchOrders)"

    def capabilities(self):
        return ["sync_products", "sync_orders"]


class JdLiveConnector(MockJdConnector):  # TODO: JOS SDK 真实实现
    pass


class MockDouyinShopConnector(MockShopMixin, BaseConnector):
    key = "douyin_shop"; name = "抖音小店"; kind = "shop"; order_prefix = "DY"
    config_env = ["douyin_shop_app_key", "douyin_shop_app_secret"]
    api_docs = "https://op.jinritemai.com (order_list)"

    def capabilities(self):
        return ["sync_products", "sync_orders"]


class DouyinShopLiveConnector(MockDouyinShopConnector):  # TODO: 抖店开放平台签名请求真实实现
    pass


class MockDouyinPublishConnector(BaseConnector):
    key = "douyin_publish"; name = "抖音发布"; kind = "publish"
    config_env = ["douyin_client_key", "douyin_client_secret"]
    api_docs = "https://developer.open-douyin.com (video/create)"

    def capabilities(self):
        return ["publish_video"]

    def publish_video(self, db: DBSession, title: str, topic: str = "") -> dict:
        if self.mode == "live":
            self._live_guard("视频发布(video/create + 审核回调)")
        rng = _rng(self.key, salt=title)
        fake_item_id = f"mockvid{rng.randint(10**14, 10**15-1)}"
        preview = {
            "item_id": fake_item_id,
            "status": "PROCESSING",
            "check_ratio": 100,
            "message": "Mock 发布成功（真实接入后：上传视频→审核→回调确认）。标题：《%s》%s" % (title, f" 话题:{topic}" if topic else ""),
        }
        return {"message": preview["message"], "items_processed": 1, "preview": [preview]}


class DouyinPublishLiveConnector(MockDouyinPublishConnector):  # TODO: 抖音内容开放平台真实实现
    pass


class MockWhatsAppConnector(BaseConnector):
    key = "whatsapp"; name = "WhatsApp"; kind = "chat"
    config_env = ["whatsapp_token", "whatsapp_phone_number_id"]
    api_docs = "https://developers.facebook.com/docs/whatsapp/cloud-api"

    def capabilities(self):
        return ["fetch_chats"]

    def fetch_chats(self, db: DBSession, since_days: int = 7) -> dict:
        if self.mode == "live":
            self._live_guard("聊天记录拉取(Conversations API)")
        rng = _rng(self.key)
        samples = [
            ("+44 7700 900123", "Hi, is the robot vacuum compatible with 220V UK plugs?"),
            ("+1 650 555 0134", "Can I combine shipping for two orders?"),
            ("+49 151 2345678", "Die Lieferung braucht lange - where is my parcel?"),
            ("+65 8123 4567", "Do you have Halal certified ingredients for the milk powder?"),
            ("+81 90 1234 5678", "返品の送料は谁负担になりますか？"),
        ][: rng.randint(3, 5)]
        preview = [{"wa_id": p, "text": t, "direction": "in",
                    "timestamp": int((datetime.now() - timedelta(hours=rng.randint(1, 24 * since_days))).timestamp())}
                   for p, t in samples]
        msg = (f"Mock 拉取近 {since_days} 天 WhatsApp 会话：{len(preview)} 条预览。"
               "真实接入后此处按 Cloud API 拉取消息并走 WhatsApp ETL 适配器写入 raw_chats（复用现有清洗/标注链路）")
        return {"message": msg, "items_processed": len(preview), "preview": preview}


class WhatsAppLiveConnector(MockWhatsAppConnector):  # TODO: Cloud API 真实实现 + WhatsAppETL 适配器
    pass


# ======================================================================
# 注册表：配置了密钥 → Live 实现（未补全则显式报错），否则 → Mock
# ======================================================================
_REGISTRY = [
    (MockTaobaoConnector, TaobaoLiveConnector),
    (MockJdConnector, JdLiveConnector),
    (MockDouyinShopConnector, DouyinShopLiveConnector),
    (MockDouyinPublishConnector, DouyinPublishLiveConnector),
    (MockWhatsAppConnector, WhatsAppLiveConnector),
]


def get_connector(key: str) -> BaseConnector:
    for mock_cls, live_cls in _REGISTRY:
        if mock_cls.key == key:
            probe = mock_cls()
            return live_cls() if probe.configured else mock_cls()
    raise KeyError(f"未知连接器: {key}")


def all_connectors() -> list[BaseConnector]:
    out = []
    for mock_cls, _live_cls in _REGISTRY:
        out.append(get_connector(mock_cls.key))
    return out


def record_job(db: DBSession, connector: BaseConnector, action: str, result: dict, failed: bool = False) -> EcConnectorJob:
    job = EcConnectorJob(
        connector_key=connector.key, action=action, mode=connector.mode,
        status="failed" if failed else "success",
        message=result.get("message", "")[:500],
        items_processed=result.get("items_processed", 0),
        payload={"preview": result.get("preview", [])[:10]},
        finished_at=datetime.now(),
    )
    db.add(job)
    db.commit()
    return job
