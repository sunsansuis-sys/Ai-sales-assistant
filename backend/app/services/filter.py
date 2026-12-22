# -*- coding: utf-8 -*-
"""
数据过滤和脱敏服务
用于过滤不适合作为知识库/训练数据的内容
"""
from app.services import telemetry as obs
import re
import unicodedata
from typing import List, Dict, Optional, Tuple
from enum import Enum


class ContentCategory(Enum):
    """内容分类"""
    VALUABLE = "valuable"           # 有价值内容（技术讨论、需求确认等）
    CHITCHAT = "chitchat"           # 闲聊
    SENSITIVE = "sensitive"         # 敏感信息
    SPAM = "spam"                   # 广告/垃圾
    SYSTEM = "system"               # 系统消息
    MEDIA = "media"                 # 纯媒体（图片、视频等）
    SHORT = "short"                 # 过短无意义


class DataFilter:
    """数据过滤器"""
    
    # 敏感信息正则模式
    SENSITIVE_PATTERNS = {
        'password': r'(?:密码|pwd|password)[：:=\s]*[^\s，。；,;]+',
        'api_key': r'(?:sk-|ak-|api[_-]?key[：:=\s]*)[a-zA-Z0-9_-]{16,}',
        'email': r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}',
        'id_card': r'(?<!\d)\d{17}[\dXx](?!\d)',
        'bank_card': r'(?<!\d)(?:\d[ -]?){15,18}\d(?!\d)',
        'phone': r'(?<!\d)(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)',
        'ip_address': r'(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)',
        'wechat': r'(?:wxid_[a-z0-9_-]+|(?:微信号?|微\s*信|wx|v信)[：:=\s]*[a-z][a-z0-9_-]{5,})',
        'url': r'(?:https?://|www\.)[a-z0-9._~:/?#@!$&()*+,;=%-]+',
        'address': r'(?:收货地址|寄送地址|地址)[：:=\s]+[^\n；;。]+',
        'name': r'(?:收件人|收货人|姓名)[：:=\s]+[\u4e00-\u9fff]{2,6}',
    }
    SHORT_INTENT = re.compile(
        r'多少钱|多钱|几钱|价钱|贵了?|便宜|包邮|能退|能换|能用|有货|现货|缺货|到货|'
        r'几天到|多久到|要了|买了|怎么买|怎么拍|怎么退|几号发|哪天发|正品|真假|'
        r'保真|好用|有用|靠谱吗|能学|学费|报名|分期|付了|已付|不要了|不买|不合适|'
        r'能发|能寄|有吗|有没|\d+(?:元|块|折|件|码|天)'
    )
    SHORT_REPLY = re.compile(
        r'(?:\d{1,6}(?:\.\d{1,2})?|[XSML]{1,4}|\d?XL|[红蓝黑白灰粉绿紫黄]色?|'
        r'可以|不行|不能|没有|没货|有|要|不要|今天|明天|后天|不用)[!！。?？]*$', re.I
    )

    # 无意义内容模式
    CHITCHAT_PATTERNS = [
        r'^[哈嘿呵嗯啊哦噢嘻]{2,}$',           # 纯语气词
        r'^[。\.]{1,}$',                        # 纯标点
        r'^(ok|OK|好的?|收到|嗯+|哦+|啊+|是的?|对的?|行|可以|谢谢|感谢|不客气|没事)$',
        r'^\[.+\]$',                           # 纯表情 [微笑]
        r'^@\S+\s*$',                          # 纯@某人
    ]
    
    # 垃圾/广告关键词（注意：电商场景下，部分词汇可能是正常内容）
    SPAM_KEYWORDS = [
        '兼职', '日赚', '月入', '躺赚', '刷单', '博彩', '赌',
        # 注意：'优惠券'、'晒单'、'返积分' 在电商客服场景是正常用语，不过滤
    ]

    # 电商场景高价值关键词（优先保留这些内容）
    SALES_VALUABLE_KEYWORDS = [
        # 价格/优惠
        '价格', '报价', '优惠', '折扣', '活动', '限时', '福利', '赠送', '到手价', '券',
        # 商品
        '尺码', '颜色', '款式', '材质', '成分', '功效', '参数', '保质期',
        # 交易
        '下单', '订单', '付款', '支付', '发货', '物流', '快递', '签收', '预售',
        # 售后
        '退货', '换货', '退款', '售后', '保修', '补发', '发票', '清关', '关税',
        # 意向
        '考虑', '太贵', '效果', '担心', '顾虑', '保障', '怎么样', '适合',
    ]
    
    # 黑名单会话（可配置）
    BLACKLIST_SESSIONS: List[str] = []
    
    # 白名单会话（如果配置，只处理白名单内的）
    WHITELIST_SESSIONS: List[str] = []
    
    def __init__(self):
        self.sensitive_compiled = {
            k: re.compile(v, re.IGNORECASE) 
            for k, v in self.SENSITIVE_PATTERNS.items()
        }
        self.chitchat_compiled = [
            re.compile(p, re.IGNORECASE) for p in self.CHITCHAT_PATTERNS
        ]
    
    def classify_content(self, content: str, msg_type: int = 1) -> ContentCategory:
        """
        对内容进行分类
        """
        if not content:
            return ContentCategory.SHORT
        
        content = self.normalize(content)
        
        # 1. 系统消息
        if msg_type == 10000:
            return ContentCategory.SYSTEM
        
        # 2. 非文本消息（图片、视频等）
        if msg_type != 1:
            return ContentCategory.MEDIA
        
        if content.lower().startswith(('<?xml', '<msg>', '<msg ')):
            return ContentCategory.SYSTEM
        if any(pattern.search(content) for pattern in self.sensitive_compiled.values()):
            return ContentCategory.SENSITIVE
        if any(pattern.match(content) for pattern in self.chitchat_compiled):
            return ContentCategory.CHITCHAT
        if not re.search(r'[\w\u4e00-\u9fff]', content):
            return ContentCategory.CHITCHAT
        if any(word in content for word in self.SPAM_KEYWORDS):
            return ContentCategory.SPAM
        if len(content) < 5 and not self.is_business(content):
            return ContentCategory.SHORT
        return ContentCategory.VALUABLE

    def is_business(self, text: str) -> bool:
        return bool(self.SHORT_INTENT.search(text)) or any(
            term in text for term in self.SALES_VALUABLE_KEYWORDS
        )

    @staticmethod
    def normalize(content: str) -> str:
        text = unicodedata.normalize('NFKC', content or '')
        return re.sub(r'[\u200b-\u200f\ufeff]', '', text).strip()

    def clean_message(self, content: str, msg_type: int, *, contextual=False):
        """只向暂存流程返回已脱敏的文本。原文检索等调用者仍保守排除敏感消息。"""
        text = self.normalize(content)
        category = self.classify_content(text, msg_type)
        masked = category == ContentCategory.SENSITIVE
        if masked:
            remainder = text
            for pattern in self.sensitive_compiled.values():
                remainder = pattern.sub(' ', remainder)
            text = self.desensitize(text)
            category = self.classify_content(remainder.strip(), msg_type)
            residual = re.sub(r'我的|这是|联系|手机|号码|电话|邮箱|微信|方式|[是为号\s,:。!]', '', remainder)
            if category != ContentCategory.VALUABLE or not residual:
                return '', ContentCategory.SENSITIVE, True
        if contextual and category in (ContentCategory.SHORT, ContentCategory.CHITCHAT):
            if self.SHORT_REPLY.fullmatch(text):
                category = ContentCategory.VALUABLE
        return (text if category == ContentCategory.VALUABLE else ''), category, masked

    def should_include(self, content: str, msg_type: int = 1, 
                       include_chitchat: bool = False) -> Tuple[bool, ContentCategory]:
        """
        判断内容是否应该包含在知识库/训练数据中
        返回: (是否包含, 分类)
        """
        category = self.classify_content(content, msg_type)
        
        if category == ContentCategory.VALUABLE:
            return True, category
        
        if category == ContentCategory.CHITCHAT and include_chitchat:
            return True, category
        
        return False, category
    
    def desensitize(self, content: str) -> str:
        """
        对敏感信息进行脱敏处理
        """
        result = self.normalize(content)
        for name, pattern in self.sensitive_compiled.items():
            result = pattern.sub(f'[{name}]', result)
        return result

    def filter_session(self, session_id: str) -> bool:
        """
        判断会话是否应该被过滤掉
        """
        # 黑名单检查
        if session_id in self.BLACKLIST_SESSIONS:
            return True
        
        # 白名单检查（如果配置了白名单，只允许白名单内的）
        if self.WHITELIST_SESSIONS and session_id not in self.WHITELIST_SESSIONS:
            return True
        
        return False
    
    def filter_messages(self, messages: List[Dict], 
                        desensitize: bool = True,
                        include_chitchat: bool = False) -> List[Dict]:
        """
        批量过滤消息
        返回过滤后的消息列表
        """
        filtered = []
        stats = {cat.value: 0 for cat in ContentCategory}
        
        for msg in messages:
            content = msg.get('content', '')
            msg_type = msg.get('msg_type', 1)
            
            should_include, category = self.should_include(
                content, msg_type, include_chitchat
            )
            stats[category.value] += 1
            
            if should_include:
                if desensitize:
                    msg = msg.copy()
                    msg['content'] = self.desensitize(content)
                filtered.append(msg)
        
        return filtered, stats


class LLMContentClassifier:
    """
    使用 LLM 进行内容分类
    更精准但速度较慢，适合高质量数据筛选
    针对电商私域场景优化
    """
    
    CLASSIFICATION_PROMPT = """请对以下电商客服聊天内容进行分类。

聊天内容：
{content}

请判断这段对话属于以下哪个类别（电商私域场景）：
1. product - 商品咨询（参数、规格、适用性）
2. price - 价格与促销（议价、券、活动）
3. logistics - 下单与物流（发货、催单、签收）
4. aftersale - 售后处理（退换、维修、补发）
5. refund - 退款挽留（退款原因、挽回沟通）
6. crossborder - 跨境与关税（清关、税费、实名）
7. review - 好评与晒单（邀评、晒单奖励）
8. repurchase - 复购激活（会员、回购、老客运营）
9. chitchat - 闲聊（日常问候、无实质内容）
10. sensitive - 敏感信息（密码、个人隐私等）
11. spam - 垃圾内容（与本店无关的广告等）

只回复类别名称，如：product"""

    def __init__(self, llm_client=None):
        self.llm_client = llm_client
    
    def classify(self, content: str) -> str:
        """使用 LLM 分类内容"""
        if not self.llm_client:
            return "unknown"
        
        try:
            from app.config import get_settings
            settings = get_settings()
            
            from app.services.model_network import model_client
            client = model_client(
                api_key=settings.deepseek_api_key or settings.openai_api_key,
                base_url=settings.deepseek_base_url or settings.openai_base_url
            )
            
            response = obs.complete(client,
                model=settings.deepseek_model if settings.deepseek_api_key else "gpt-4o-mini",
                messages=[
                    {"role": "user", "content": self.CLASSIFICATION_PROMPT.format(content=content[:1000])}
                ],
                temperature=0,
                max_tokens=20
            )
            
            return response.choices[0].message.content.strip().lower()
        except Exception as e:
            print(f"LLM classification error: {e}")
            return "unknown"


# 单例
_data_filter: Optional[DataFilter] = None

def get_data_filter() -> DataFilter:
    """获取数据过滤器单例"""
    global _data_filter
    if _data_filter is None:
        _data_filter = DataFilter()
    return _data_filter
