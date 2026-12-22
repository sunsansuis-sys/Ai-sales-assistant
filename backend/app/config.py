# -*- coding: utf-8 -*-
"""
应用配置
"""
from pydantic_settings import BaseSettings
from pydantic import Field
from functools import lru_cache
from typing import Literal
import os


class Settings(BaseSettings):
    """应用设置"""
    
    # 数据库配置（默认与 Docker / 线上保持一致）
    database_url: str = "postgresql://postgres@localhost:5432/aiwxchat"
    
    model_proxy_mode: Literal['system','direct'] = 'system'

    # OpenAI 配置
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    
    # 当前标注模型每百万 Token 单价（人民币），未配置时只统计用量
    annotation_input_per_million: float | None = Field(None, ge=0, allow_inf_nan=False)
    annotation_output_per_million: float | None = Field(None, ge=0, allow_inf_nan=False)

    # DeepSeek 配置
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model: str = "deepseek-chat"  # 走百炼等兼容端点时改为对应模型ID，如 deepseek-v4-flash
    
    # 云端 Embedding API（DashScope / Ark，OpenAI 兼容接口）
    ark_api_key: str = ""
    ark_embedding_model: str = "text-embedding-v3"
    ark_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"

    # Embedding 独立配置（优先于 ark_*，用于本地 bge-m3 等自建服务；
    # 留空则回退到 ark_*，与课程原行为保持一致）
    embedding_api_key: str = ""
    embedding_base_url: str = ""
    embedding_model: str = ""
    
    # 豆包视觉理解模型（火山方舟）
    ark_vision_api_key: str = ""  # 火山方舟独立 API Key（与 DashScope 的 ark_api_key 不同）
    ark_vision_model: str = "ep-20260325211910-2s55z"
    ark_vision_base_url: str = "https://ark.cn-beijing.volces.com/api/v3"
    
    # ===== 电商数据中心：外部平台接入配置（当前留空 = 走 Mock；填了即用真实实现）=====
    # 淘宝/天猫开放平台
    taobao_app_key: str = ""
    taobao_app_secret: str = ""
    taobao_session_key: str = ""
    # 京东开放平台（JOS）
    jd_app_key: str = ""
    jd_app_secret: str = ""
    # 抖音电商（抖店开放平台）
    douyin_shop_app_key: str = ""
    douyin_shop_app_secret: str = ""
    # 抖音内容开放平台（发布视频）
    douyin_client_key: str = ""
    douyin_client_secret: str = ""
    # WhatsApp Business Cloud API
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    # 店铺数据每次 Mock 同步生成的订单条数上限
    shop_sync_batch_size: int = 15
    # ASR 引擎：mock / whisper / dashscope（旧版语音页面，多模态库另行选择）
    asr_engine: str = "mock"
    media_qwen_ocr: str = 'qwen-vl-ocr'
    media_qwen_asr: str = 'qwen3-asr-flash'
    media_qwen_vision: str = 'qwen3-vl-plus'
    media_reason_model: str = 'deepseek-v4.1-flash'
    media_reason_enabled: bool = True
    media_rates: dict[str, list[float]] = Field(default_factory=lambda: {
        'qwen-vl-ocr': [0.3, 0.5], 'qwen3-asr-flash': [0.00022],
        'qwen3-vl-plus': [1, 10], 'deepseek-v4.1-flash': [2, 8]})
    media_python: str = "D:/AI_Models/environments/sales-media/Scripts/python.exe"
    whisper_model_dir: str = "D:/AI_Models/models/faster-whisper-tiny"

    # 微信数据库路径（默认与 docker-compose 挂载源保持一致）
    wechat_db_path: str = "../Msg/Msg"
    
    # 微信语音文件路径
    voice_file_path: str = "../FileStorage/Voice"
    
    # 火山引擎 OSS (TOS) 配置
    tos_access_key: str = ""
    tos_secret_key: str = ""
    tos_endpoint: str = ""        # e.g. https://tos-cn-beijing.volces.com
    tos_region: str = "cn-beijing"
    tos_bucket: str = ""
    tos_path_prefix: str = ""   # TOS 路径前缀，区分环境（如 dev/ prod/）
    
    # RAG 检索配置。Reranker 仅在显式配置独立服务后启用。
    rag_candidate_limit: int = Field(40, ge=5, le=200)
    rag_rrf_k: int = Field(60, ge=1, le=500)
    rag_rerank_limit: int = Field(20, ge=1, le=100)
    rag_index_ttl_seconds: int = Field(60, ge=0, le=3600)
    rag_rerank_url: str = ""
    rag_rerank_model: str = "BAAI/bge-reranker-v2-m3"
    rag_rerank_api_key: str = ""
    rag_rerank_min_score: float | None = Field(None, allow_inf_nan=False)
    rag_rerank_timeout: float = Field(5.0, gt=0, le=30)
    rag_article_similarity_threshold: float = 0.55   # knowledge_articles 最低相似度
    rag_chunk_similarity_threshold: float = 0.40     # knowledge_chunks 最低相似度
    rag_llm_max_tokens: int = 1500                   # LLM 回答最大 token 数
    rag_local_adapter: str = Field('', pattern=r'^(?:[A-Za-z0-9][A-Za-z0-9_-]{0,63})?$')
    rag_context_max_chars: int = 6000                 # 拼给 LLM 的上下文最大字符数
    
    # 知识库构建配置
    chunk_time_window_seconds: int = 300             # 切片时间窗口（秒）
    chunk_min_messages: int = 3                      # 最少消息数
    chunk_max_messages: int = 30                     # 最多消息数
    chunk_min_content_length: int = 80               # chunk 最低字数门槛
    chunk_min_quality_score: float = 0.4             # chunk 最低质量分（0~1）
    
    build_version: str = Field('local', pattern=r'^[a-zA-Z0-9_.-]{1,128}$')
    release_profile: str = 'v1'
    rag_qwen_model: str = 'qwen-plus'
    rag_openai_model: str = 'gpt-4o-mini'
    rag_prompt: str = Field('', exclude=True)

    # JWT 认证配置
    jwt_secret_key: str = ""

    def model_post_init(self, __context):
        if len(self.jwt_secret_key) < 32 or self.jwt_secret_key == "aiwxchat-dev-secret-key-change-in-production":
            if self.app_env.lower() in ('prod','production'):
                raise ValueError('请配置独立随机 JWT_SECRET_KEY（至少 32 字符）')
            import secrets
            self.jwt_secret_key = secrets.token_urlsafe(48)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    
    db_pool_size: int = Field(12,ge=1,le=100)
    db_pool_overflow: int = Field(8,ge=0,le=100)
    db_pool_wait: float = Field(4,gt=0,le=60)
    rag_parallelism: int = Field(12,ge=1,le=100)
    rag_user_qps: int = Field(100,ge=1)
    model_concurrency: int = Field(8,ge=1,le=128)
    model_wait_seconds: float = Field(1,ge=0,le=30)
    model_qps: int = Field(20,ge=1)
    model_burst: int = Field(32,ge=1)
    model_failures: int = Field(5,ge=1)
    model_cooldown: float = Field(30,gt=0)
    mcp_pool_size: int = Field(2,ge=0,le=8)
    redis_url: str = ''
    rag_cache_ttl: int = Field(60,ge=0,le=3600)
    rag_cache_entries: int = Field(256,ge=1,le=4096)
    rag_semantic_similarity: float = Field(0.985,ge=0.9,le=1)
    job_workers: int = Field(2,ge=1,le=8)
    pg_ann_enabled: bool = False
    pg_ef_search: int = Field(100,ge=10,le=1000)

    mcp_enabled: bool = True
    mcp_timeout_seconds: int = Field(30,ge=2,le=120)

    observability_enabled: bool = True
    observability_stream_usage: bool = True
    otel_service_name: str = 'aiwxchat'
    otel_exporter_otlp_endpoint: str = ''
    observability_retention_days: int = Field(7, ge=1, le=90)
    observability_slow_ms: int = Field(3000, ge=1)
    # CNY per million input and output tokens. Empty means unknown, never inferred.
    observability_rates: dict[str, list[float]] = Field(default_factory=dict)

    # 服务配置
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    debug: bool = True
    app_env: str = "dev"       # dev / prod，区分本地和线上环境
    job_worker_enabled: bool = True
    job_poll_seconds: float = Field(2, ge=0.2, le=60)
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    """获取配置单例"""
    from app.releases import load
    initial = Settings()
    data = load(initial.release_profile)
    defaults = {k:v for k,v in data['defaults'].items() if k not in initial.model_fields_set}
    return Settings.model_validate({**initial.model_dump(), **defaults, 'rag_prompt':data['prompt']})
