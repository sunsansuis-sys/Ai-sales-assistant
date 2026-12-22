# -*- coding: utf-8 -*-
"""
大模型训练数据生成服务
将微信聊天记录转换为高质量的训练数据
"""
import re
import json
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field, asdict
from enum import Enum
from datetime import datetime
import hashlib

from pydantic import BaseModel


# ==================== 数据模型 ====================

class DataQuality(str, Enum):
    """数据质量等级"""
    HIGH = "high"           # 高质量：完整问答、技术讨论
    MEDIUM = "medium"       # 中等：有价值但不完整
    LOW = "low"             # 低质量：闲聊、碎片
    REJECTED = "rejected"   # 拒绝：敏感、无意义


class ContentCategory(str, Enum):
    """内容分类 - 电商私域场景"""
    PRODUCT = "product"               # 商品咨询
    PRICE = "price"                   # 价格与促销
    LOGISTICS = "logistics"           # 下单与物流
    AFTERSALE = "aftersale"           # 售后处理
    REFUND = "refund"                 # 退款挽留
    CROSSBORDER = "crossborder"       # 跨境与关税
    REVIEW = "review"                 # 好评与晒单
    REPURCHASE = "repurchase"         # 复购激活
    QA = "qa"                         # 问答
    KNOWLEDGE = "knowledge"           # 商品知识
    CASUAL = "casual"                 # 闲聊
    NOTIFICATION = "notification"     # 通知


@dataclass
class ConversationTurn:
    """对话轮次"""
    role: str           # user / assistant / system
    content: str
    sender: str = ""    # 原始发送者
    timestamp: int = 0


@dataclass
class TrainingExample:
    """训练样本"""
    id: str
    conversations: List[ConversationTurn]
    category: ContentCategory = ContentCategory.CASUAL
    quality: DataQuality = DataQuality.MEDIUM
    source_session: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


# ==================== 清洗规则 ====================

class DataCleaningRules:
    """数据清洗规则配置"""
    
    # 完全过滤的内容模式
    REJECT_PATTERNS = [
        r'^\[.*\]$',                    # 纯表情 [微笑]
        r'^<?xml.*',                    # XML 消息
        r'^https?://\S+$',              # 纯链接
        r'^\d+$',                       # 纯数字
        r'^[哈呵嘿]{2,}$',              # 哈哈哈
        r'^[嗯恩唔]{1,3}$',             # 嗯嗯
        r'^(好的?|OK|ok|收到|谢谢|感谢|不客气|没事)$',  # 简单回复
        r'^(在吗|在不|忙吗|方便吗)\??$',  # 无意义开场
        r'^\?+$',                       # 纯问号
        r'^\.+$',                       # 纯句号
    ]
    
    # 敏感信息模式 (需要脱敏)
    SENSITIVE_PATTERNS = [
        (r'\b1[3-9]\d{9}\b', '[手机号]'),                    # 手机号
        (r'\b\d{15,18}[xX]?\b', '[身份证]'),                 # 身份证
        (r'\b\d{16,19}\b', '[银行卡]'),                      # 银行卡
        (r'(密码|口令|password)[:：\s]*\S+', r'\1:[已脱敏]'),  # 密码
        (r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', '[邮箱]'),  # 邮箱
        (r'(验证码|验证|code)[:：\s]*\d{4,6}', r'\1:[已脱敏]'),  # 验证码
    ]
    
    # 高价值内容关键词 - 电商私域场景
    HIGH_VALUE_KEYWORDS = [
        # 交易话术
        '价格', '报价', '优惠', '折扣', '活动', '限时', '赠品', '福利',
        '下单', '付款', '支付', '拍下', '订单', '预售', '改价',
        # 商品相关
        '参数', '规格', '材质', '尺寸', '型号', '颜色', '续航', '容量',
        '库存', '现货', '缺货', '到货', '补货', '保修', '质保',
        # 物流清关
        '发货', '快递', '物流', '签收', '运费', '包邮', '清关', '关税',
        '海外仓', '运单', '顺丰',
        # 售后退换
        '退货', '换货', '无理由', '退款', '维修', '补发', '破损',
        '运费险', '三包', '发票', '报销', '税号',
        # 会员复购
        '会员', '积分', '等级', '权益', '复购', '回购', '好评', '晒单',
        # 问答类
        '怎么', '如何', '为什么', '什么是', '能不能', '可以吗', '请问',
        '多少钱', '几天', '多久', '包含', '有没有', '适合',
    ]
    
    # 最小内容长度
    MIN_CONTENT_LENGTH = 5
    MIN_CONVERSATION_TURNS = 2
    MAX_SINGLE_MESSAGE_LENGTH = 2000


class DataCleaner:
    """数据清洗器"""
    
    def __init__(self, rules: DataCleaningRules = None):
        self.rules = rules or DataCleaningRules()
        self._compiled_reject = [re.compile(p, re.IGNORECASE) for p in self.rules.REJECT_PATTERNS]
        self._compiled_sensitive = [(re.compile(p[0], re.IGNORECASE), p[1]) for p in self.rules.SENSITIVE_PATTERNS]
    
    def should_reject(self, content: str) -> bool:
        """判断是否应该拒绝该内容"""
        if not content or len(content.strip()) < self.rules.MIN_CONTENT_LENGTH:
            return True
        
        content = content.strip()
        for pattern in self._compiled_reject:
            if pattern.match(content):
                return True
        
        return False
    
    def desensitize(self, content: str) -> str:
        """脱敏处理"""
        for pattern, replacement in self._compiled_sensitive:
            content = pattern.sub(replacement, content)
        return content
    
    def clean(self, content: str) -> Optional[str]:
        """清洗单条内容，返回 None 表示应该丢弃"""
        if self.should_reject(content):
            return None
        
        # 脱敏
        content = self.desensitize(content)
        
        # 截断过长内容
        if len(content) > self.rules.MAX_SINGLE_MESSAGE_LENGTH:
            content = content[:self.rules.MAX_SINGLE_MESSAGE_LENGTH] + "..."
        
        return content.strip()
    
    def has_high_value_keywords(self, content: str) -> bool:
        """检查是否包含高价值关键词"""
        content_lower = content.lower()
        return any(kw.lower() in content_lower for kw in self.rules.HIGH_VALUE_KEYWORDS)


# ==================== 对话重构 ====================

class ConversationBuilder:
    """对话重构器 - 将碎片消息组装成完整对话"""
    
    def __init__(
        self,
        time_window_seconds: int = 300,  # 5分钟内的消息视为同一对话
        max_turns_per_conversation: int = 20,
        my_identifiers: List[str] = None  # "我"的标识列表
    ):
        self.time_window = time_window_seconds
        self.max_turns = max_turns_per_conversation
        self.my_ids = set(my_identifiers or ["我"])
    
    def is_me(self, sender: str) -> bool:
        """判断是否是"我"发送的"""
        return sender in self.my_ids or sender == "我"
    
    def build_conversations(
        self, 
        messages: List[Dict[str, Any]]
    ) -> List[List[Dict[str, Any]]]:
        """
        将消息列表切分为多个对话
        
        Args:
            messages: 按时间排序的消息列表，每条包含 sender, content, timestamp
        
        Returns:
            对话列表，每个对话是消息列表
        """
        if not messages:
            return []
        
        conversations = []
        current_conv = []
        last_time = messages[0].get('timestamp', 0)
        
        for msg in messages:
            msg_time = msg.get('timestamp', 0)
            
            # 时间窗口切分
            if msg_time - last_time > self.time_window and current_conv:
                conversations.append(current_conv)
                current_conv = []
            
            # 轮次数量限制
            if len(current_conv) >= self.max_turns:
                conversations.append(current_conv)
                current_conv = []
            
            current_conv.append(msg)
            last_time = msg_time
        
        if current_conv:
            conversations.append(current_conv)
        
        return conversations
    
    def to_turns(
        self, 
        messages: List[Dict[str, Any]], 
        merge_consecutive: bool = True
    ) -> List[ConversationTurn]:
        """
        将消息转换为标准对话轮次
        
        Args:
            messages: 消息列表
            merge_consecutive: 是否合并同一人连续发送的消息
        
        Returns:
            对话轮次列表
        """
        if not messages:
            return []
        
        turns = []
        current_role = None
        current_content = []
        current_sender = ""
        
        for msg in messages:
            sender = msg.get('sender_name') or msg.get('sender', '未知')
            content = msg.get('content', '')
            is_sender = msg.get('is_sender', False)
            
            # 确定角色
            role = "assistant" if (self.is_me(sender) or is_sender) else "user"
            
            if merge_consecutive and role == current_role:
                # 合并同角色连续消息
                current_content.append(content)
            else:
                # 保存之前的轮次
                if current_content:
                    turns.append(ConversationTurn(
                        role=current_role,
                        content="\n".join(current_content),
                        sender=current_sender
                    ))
                
                current_role = role
                current_content = [content]
                current_sender = sender
        
        # 保存最后一个轮次
        if current_content:
            turns.append(ConversationTurn(
                role=current_role,
                content="\n".join(current_content),
                sender=current_sender
            ))
        
        return turns


# ==================== 质量评估 ====================

class QualityEvaluator:
    """数据质量评估器"""
    
    def __init__(self, cleaner: DataCleaner = None):
        self.cleaner = cleaner or DataCleaner()
    
    def evaluate(self, turns: List[ConversationTurn]) -> Tuple[DataQuality, float]:
        """
        评估对话质量
        
        Returns:
            (质量等级, 分数 0-1)
        """
        if len(turns) < 2:
            return DataQuality.REJECTED, 0.0
        
        score = 0.0
        factors = []
        
        # 因素1: 对话轮次数 (0-0.2)
        turn_score = min(len(turns) / 10, 1.0) * 0.2
        factors.append(('turns', turn_score))
        score += turn_score
        
        # 因素2: 平均内容长度 (0-0.2)
        avg_length = sum(len(t.content) for t in turns) / len(turns)
        length_score = min(avg_length / 100, 1.0) * 0.2
        factors.append(('length', length_score))
        score += length_score
        
        # 因素3: 是否包含问答结构 (0-0.3)
        has_question = any('?' in t.content or '？' in t.content for t in turns if t.role == 'user')
        has_answer = any(len(t.content) > 20 for t in turns if t.role == 'assistant')
        qa_score = 0.3 if (has_question and has_answer) else 0.1
        factors.append(('qa_structure', qa_score))
        score += qa_score
        
        # 因素4: 高价值关键词 (0-0.3)
        all_content = " ".join(t.content for t in turns)
        keyword_count = sum(1 for kw in DataCleaningRules.HIGH_VALUE_KEYWORDS if kw.lower() in all_content.lower())
        keyword_score = min(keyword_count / 5, 1.0) * 0.3
        factors.append(('keywords', keyword_score))
        score += keyword_score
        
        # 确定质量等级
        if score >= 0.7:
            quality = DataQuality.HIGH
        elif score >= 0.4:
            quality = DataQuality.MEDIUM
        elif score >= 0.2:
            quality = DataQuality.LOW
        else:
            quality = DataQuality.REJECTED
        
        return quality, score
    
    def categorize(self, turns: List[ConversationTurn]) -> ContentCategory:
        """内容分类 - 电商私域场景"""
        all_content = " ".join(t.content for t in turns).lower()

        # 跨境清关（特征最强，优先）
        cross_keywords = ['关税', '清关', '报关', '跨境', '海外仓', '行邮', '被税']
        if any(kw in all_content for kw in cross_keywords):
            return ContentCategory.CROSSBORDER

        # 退款挽留
        refund_keywords = ['退款', '退钱', '退掉', '仅退款', '退货退款', '不想要了']
        if any(kw in all_content for kw in refund_keywords):
            return ContentCategory.REFUND

        # 售后处理
        aftersale_keywords = ['退货', '换货', '维修', '补发', '破损', '质量问题',
                              '运费险', '无理由', '保修', '故障', '少发', '漏发']
        if any(kw in all_content for kw in aftersale_keywords):
            return ContentCategory.AFTERSALE

        # 物流发货
        logistics_keywords = ['发货', '快递', '物流', '签收', '运单', '催单',
                              '几天到', '顺丰', '中通', '圆通', '还没收到']
        if any(kw in all_content for kw in logistics_keywords):
            return ContentCategory.LOGISTICS

        # 复购/会员/好评
        repurchase_keywords = ['回购', '再买', '老客', '会员', '积分', '权益',
                               '好评', '晒单', '返现', '推荐']
        if any(kw in all_content for kw in repurchase_keywords):
            return ContentCategory.REPURCHASE

        # 下单转化
        closing_keywords = ['下单', '拍下', '付款', '支付', '订单', '改价', '地址', '怎么买']
        if any(kw in all_content for kw in closing_keywords):
            return ContentCategory.LOGISTICS

        # 价格促销
        price_keywords = ['价格', '多少钱', '报价', '优惠', '折扣', '活动', '券',
                          '满减', '太贵', '便宜', '涨价', '赠品', '秒杀']
        if any(kw in all_content for kw in price_keywords):
            return ContentCategory.PRICE

        # 商品咨询
        product_keywords = ['参数', '尺寸', '材质', '型号', '规格', '续航', '容量',
                            '颜色', '库存', '现货', '怎么用', '适合', '兼容', '功率']
        if any(kw in all_content for kw in product_keywords):
            return ContentCategory.PRODUCT

        # 问答类
        if any(c in all_content for c in ['怎么', '如何', '什么', '为什么', '?', '？',
                                          '想问', '想了解', '能不能']):
            return ContentCategory.QA

        return ContentCategory.CASUAL


# ==================== 格式导出 ====================

class TrainingDataExporter:
    """训练数据导出器"""
    
    # 常见商品价格（需要脱敏）
    COURSE_PRICES = [
        '1999', '2999', '3999', '4999', '5999', '6999', '7999', '8999', '9999',
        '1888', '2888', '3888', '4888', '5888', '6888', '7888', '8888', '9888',
        '4499', '4299', '3599', '5499', '5299',  # 常见优惠价格
        '1000', '2000', '3000', '4000', '5000', '6000', '7000', '8000', '9000',  # 整千
        '1500', '2500', '3500', '4500', '5500',  # 整千五
    ]
    
    @staticmethod
    def _desensitize_content(text: str) -> str:
        """
        脱敏处理商品价格信息
        
        脱敏：商品价格、优惠价、定金尾款
        保留：薪资信息（10k/20k等）
        """
        import re
        result = text
        
        # 1. 常见商品价格
        # 注意：Python 3 中 \b 使用 Unicode 边界，中文字符属于 \w，
        # 所以 \b3999\b 无法匹配 "说3999"。改用 (?<!\d) 和 (?!\d)
        for price in TrainingDataExporter.COURSE_PRICES:
            result = re.sub(rf'(?<!\d){price}(?!\d)', '[商品价格]', result)
        
        # 2. 明确的价格语境
        result = re.sub(r'(原价|现价|优惠价?|特价|活动价|首发价?)[\s:：]*(\d{3,5})', r'\1[价格详询]', result)
        
        # 3. 定金尾款相关
        result = re.sub(r'(到手价|售价|定金|尾款|全款)[\s:：]*(\d{3,5})', r'\1[价格详询]', result)
        
        # 4. 涨价/降价/优惠金额语境
        result = re.sub(r'(涨了?|降了?|优惠了?|便宜了?|减了?)[\s]?(\d{3,5})', r'\1[若干]', result)
        
        # 5. 给你xx价格的报价语境
        result = re.sub(r'给你[\s]?(\d{4,5})', '给你[优惠价]', result)
        result = re.sub(r'(\d{4,5})[\s]?给你', '[优惠价]给你', result)
        
        # ===== 致命红线内容处理 =====
        
        # 6. 直接报价模式
        result = re.sub(r'都是(\d{4,5})来的', '都是[商品价格]来的', result)
        result = re.sub(r'直接转我[吧]?(\d{4,5})', '直接转[价格详询]', result)
        result = re.sub(r'转我(\d{4,5})', '转[价格详询]', result)
        result = re.sub(r'我亏(\d{3,5})', '我亏[若干]', result)
        
        # 7. 支付方式询问
        result = re.sub(r'微信还是支付宝[还是信用卡]*', '付款方式私聊教务', result)
        result = re.sub(r'支付宝[账号帐号]?', '付款方式私聊教务', result)
        result = re.sub(r'直接转就?行了?', '直接找教务办理', result)
        
        # 8. 垃圾噪音过滤
        result = re.sub(r'飞书用户名[是]?多少', '信息已私发', result)
        result = re.sub(r'你飞书用户名', '你的账号信息', result)
        # URL 直接移除（不再留占位符）
        result = re.sub(r'https?://[^\s\u4e00-\u9fa5]+', '', result)
        # 协议相对URL (//domain.com/...)
        result = re.sub(r'(?<![:\w])//[a-zA-Z0-9\-]+\.[a-zA-Z0-9\-./\w]+', '', result)
        # 已知域名
        result = re.sub(r'jianxuanguan[.\w/\-]*', '', result)
        result = re.sub(r'feishu\.cn[/\w\-]*', '', result)
        # 清理多余空格和空行
        result = re.sub(r'  +', ' ', result)
        result = re.sub(r'\n\s*\n\s*\n', '\n\n', result)
        
        return result
    
    @staticmethod
    def _should_skip_conversation(turns: list, min_turns: int = 4) -> bool:
        """检查对话是否应该被跳过（过短）"""
        return len(turns) < min_turns
    
    @staticmethod
    def _truncate_conversation(turns: list, max_turns: int = 40) -> list:
        """截断过长对话"""
        if len(turns) <= max_turns:
            return turns
        return turns[:max_turns]
    
    @staticmethod
    def to_sharegpt(examples: List[TrainingExample], include_system: bool = True) -> List[Dict]:
        """
        导出为 ShareGPT 格式
        适用于：LLaMA-Factory, FastChat 等
        """
        dataset = []
        
        # 根据分类选择不同的 system prompt（电商私域人设）
        SYSTEM_PROMPTS = {
            ContentCategory.PRODUCT: "我是优蓝甄品的选品顾问小蓝，熟悉全店商品的参数、规格与适配场景，能按客户用途给出准确推荐，拿不准的先问使用场景再答。",
            ContentCategory.PRICE: "我是优蓝甄品的活动助手小蓝，擅长把优惠、满减、赠品和会员价算给客户听。红线：不虚构折扣，到手价以页面活动为准。",
            ContentCategory.LOGISTICS: "我是优蓝甄品的物流跟单小蓝，负责催发货、查快递、盯签收。默认48小时内发货，跨境包裹额外3-7天清关。",
            ContentCategory.AFTERSALE: "我是优蓝甄品的售后专员小蓝，处理退换货、维修和补发。7天无理由、15天包换、运费险全覆盖，先安抚再给方案。",
            ContentCategory.REFUND: "我是优蓝甄品的退款处理小蓝，先了解真实原因，再用优惠券/补发/部分退款挽留；退款金额超2000元转人工审核，不擅自承诺秒退。",
            ContentCategory.CROSSBORDER: "我是优蓝甄品的跨境关务小蓝，讲清关税、清关时效与申报材料，主动提醒行邮税和退货退税流程。",
            ContentCategory.REVIEW: "我是优蓝甄品的小蓝，负责好评邀约与晒单活动。遵守平台规则：只邀约不刷单，先解决问题再提请求。",
            ContentCategory.REPURCHASE: "我是优蓝甄品的会员运营小蓝，熟悉积分、等级和生日权益，善于在回访中自然带出复购与老客专属券。",
            ContentCategory.QA: "我是优蓝甄品的小蓝，耐心解答客户关于商品、订单、售后的各类问题，回答简短准确。",
            ContentCategory.KNOWLEDGE: "我是优蓝甄品的商品知识官小蓝，擅长讲解材质、工艺、使用与保养知识，把参数讲成大白话。",
        }
        DEFAULT_PROMPT = "我是优蓝甄品的私域导购小蓝，擅长商品推荐、订单跟进与售后服务，说话简短利落。"
        
        for ex in examples:
            conversations = []
            
            if include_system:
                system_prompt = SYSTEM_PROMPTS.get(ex.category, DEFAULT_PROMPT)
                conversations.append({
                    "from": "system",
                    "value": system_prompt
                })
            
            for turn in ex.conversations:
                content = TrainingDataExporter._desensitize_content(turn.content)
                conversations.append({
                    "from": "gpt" if turn.role == "assistant" else "human",
                    "value": content
                })
            
            if len(conversations) > (1 if include_system else 0):
                dataset.append({
                    "id": ex.id,
                    "conversations": conversations,
                    "category": ex.category.value,
                    "quality": ex.quality.value
                })
        
        return dataset
    
    @staticmethod
    def to_alpaca(examples: List[TrainingExample]) -> List[Dict]:
        """
        导出为 Alpaca 格式
        适用于：Stanford Alpaca, text-generation-webui 等
        """
        dataset = []
        
        for ex in examples:
            turns = ex.conversations
            
            # 寻找问答对
            for i in range(len(turns) - 1):
                if turns[i].role == "user" and turns[i + 1].role == "assistant":
                    # 收集上下文
                    context = ""
                    if i > 0:
                        context = "\n".join(t.content for t in turns[:i])
                    
                    dataset.append({
                        "instruction": TrainingDataExporter._desensitize_content(turns[i].content),
                        "input": TrainingDataExporter._desensitize_content(context[:500]) if context else "",
                        "output": TrainingDataExporter._desensitize_content(turns[i + 1].content),
                        "category": ex.category.value
                    })
        
        return dataset
    
    @staticmethod
    def to_openai_chat(examples: List[TrainingExample]) -> List[Dict]:
        """
        导出为 OpenAI Chat 格式
        适用于：OpenAI Fine-tuning
        """
        dataset = []
        
        for ex in examples:
            messages = [
                {"role": "system", "content": "你是一位专业的电商私域导购，擅长与客户沟通、解答疑问、处理售后、促成下单。"}
            ]
            
            for turn in ex.conversations:
                content = TrainingDataExporter._desensitize_content(turn.content)
                messages.append({
                    "role": turn.role if turn.role in ["user", "assistant"] else "user",
                    "content": content
                })
            
            dataset.append({"messages": messages})
        
        return dataset
    
    @staticmethod
    def to_jsonl(examples: List[TrainingExample]) -> List[Dict]:
        """
        导出为 JSONL 格式
        通用格式，保留完整信息
        """
        dataset = []
        
        for ex in examples:
            # 构建对话文本
            conversation_text = []
            for turn in ex.conversations:
                role_label = "用户" if turn.role == "user" else "助手"
                content = TrainingDataExporter._desensitize_content(turn.content)
                conversation_text.append(f"{role_label}: {content}")
            
            dataset.append({
                "id": ex.id,
                "text": "\n".join(conversation_text),
                "conversations": [
                    {"role": t.role, "content": TrainingDataExporter._desensitize_content(t.content)}
                    for t in ex.conversations
                ],
                "category": ex.category.value,
                "quality": ex.quality.value,
                "session_id": ex.source_session,
                "metadata": ex.metadata
            })
        
        return dataset
    
    @staticmethod
    def to_dpo_pairs(examples: List[TrainingExample]) -> List[Dict]:
        """
        导出为 DPO 偏好对格式
        需要有 chosen/rejected 对
        注意：这需要人工标注或 LLM 打分来生成偏好对
        """
        # TODO: 实现 DPO 格式导出
        # 需要额外的偏好标注数据
        return []
    
    @staticmethod
    def to_rag(examples: List[TrainingExample]) -> List[Dict]:
        """
        导出为 RAG 知识库格式
        每条数据为 question + answer 的问答对
        适用于：火山引擎等知识库平台
        """
        dataset = []
        
        for ex in examples:
            turns = ex.conversations
            
            # 提取所有 user 和 assistant 消息
            user_contents = [t.content for t in turns if t.role == "user"]
            assist_contents = [t.content for t in turns if t.role == "assistant"]
            
            if not user_contents or not assist_contents:
                continue
            
            # 将第一个 user 消息作为 question，所有 assistant 回复合并为 answer
            question = TrainingDataExporter._desensitize_content(user_contents[0])
            answer = "\n".join(
                TrainingDataExporter._desensitize_content(c) for c in assist_contents
            )
            
            dataset.append({
                "question": question,
                "answer": answer,
                "category": ex.category.value
            })
        
        return dataset


# ==================== 主处理流程 ====================

class TrainingDataPipeline:
    """训练数据生成主流程"""
    
    def __init__(
        self,
        cleaner: DataCleaner = None,
        builder: ConversationBuilder = None,
        evaluator: QualityEvaluator = None,
        min_quality: DataQuality = DataQuality.MEDIUM,
        merge_consecutive: bool = False  # 默认为 False
    ):
        self.cleaner = cleaner or DataCleaner()
        self.builder = builder or ConversationBuilder()
        self.evaluator = evaluator or QualityEvaluator(self.cleaner)
        self.min_quality = min_quality
        self.merge_consecutive = merge_consecutive
    
    def process_session(
        self, 
        session_id: str,
        messages: List[Dict[str, Any]]
    ) -> List[TrainingExample]:
        """
        处理单个会话的消息
        
        Args:
            session_id: 会话ID
            messages: 原始消息列表
        
        Returns:
            训练样本列表
        """
        examples = []
        
        # Step 1: 清洗
        cleaned_messages = []
        for msg in messages:
            content = msg.get('content', '')
            cleaned_content = self.cleaner.clean(content)
            if cleaned_content:
                cleaned_msg = msg.copy()
                cleaned_msg['content'] = cleaned_content
                cleaned_messages.append(cleaned_msg)
        
        if not cleaned_messages:
            return []
        
        # Step 2: 切分对话
        conversations = self.builder.build_conversations(cleaned_messages)
        
        # Step 3: 转换 & 评估
        for i, conv in enumerate(conversations):
            turns = self.builder.to_turns(conv, merge_consecutive=self.merge_consecutive)
            
            if len(turns) < 2:
                continue
            
            quality, score = self.evaluator.evaluate(turns)
            
            # 质量过滤
            quality_order = [DataQuality.REJECTED, DataQuality.LOW, DataQuality.MEDIUM, DataQuality.HIGH]
            if quality_order.index(quality) < quality_order.index(self.min_quality):
                continue
            
            category = self.evaluator.categorize(turns)
            
            # 生成唯一ID
            example_id = hashlib.md5(f"{session_id}_{i}_{turns[0].content[:20]}".encode()).hexdigest()[:12]
            
            examples.append(TrainingExample(
                id=example_id,
                conversations=turns,
                category=category,
                quality=quality,
                source_session=session_id,
                metadata={
                    "score": score,
                    "turn_count": len(turns),
                    "total_length": sum(len(t.content) for t in turns)
                }
            ))
        
        return examples
    
    def export(
        self,
        examples: List[TrainingExample],
        format: str = "sharegpt"
    ) -> List[Dict]:
        """导出为指定格式"""
        if format == "sharegpt":
            return TrainingDataExporter.to_sharegpt(examples)
        elif format == "alpaca":
            return TrainingDataExporter.to_alpaca(examples)
        elif format == "openai":
            return TrainingDataExporter.to_openai_chat(examples)
        elif format == "jsonl":
            return TrainingDataExporter.to_jsonl(examples)
        elif format == "rag":
            return TrainingDataExporter.to_rag(examples)
        elif format == "dpo":
            return TrainingDataExporter.to_dpo_pairs(examples)
        else:
            raise ValueError(f"Unknown format: {format}")
    
    def get_statistics(self, examples: List[TrainingExample]) -> Dict[str, Any]:
        """生成数据集统计信息"""
        if not examples:
            return {"total": 0}
        
        stats = {
            "total": len(examples),
            "by_quality": {},
            "by_category": {},
            "avg_turns": 0,
            "avg_length": 0
        }
        
        total_turns = 0
        total_length = 0
        
        for ex in examples:
            # 质量分布
            q = ex.quality.value
            stats["by_quality"][q] = stats["by_quality"].get(q, 0) + 1
            
            # 类别分布
            c = ex.category.value
            stats["by_category"][c] = stats["by_category"].get(c, 0) + 1
            
            # 长度统计
            total_turns += len(ex.conversations)
            total_length += sum(len(t.content) for t in ex.conversations)
        
        stats["avg_turns"] = round(total_turns / len(examples), 2)
        stats["avg_length"] = round(total_length / len(examples), 2)
        
        return stats
