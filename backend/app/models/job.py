"""持久化任务与知识库构建暂存表。任务元数据不保存对话正文或模型凭据。"""
import time

from sqlalchemy import Column, Float, Index, Integer, JSON, String, Table

from app.models.chat import KnowledgeChunk
from app.models.database import Base


class Job(Base):
    __tablename__ = 'pipeline_jobs'
    id = Column(Integer, primary_key=True)
    kind = Column(String(20), nullable=False)
    # 运行或等待人工处理时占用唯一槽，完成和取消后置空。
    slot = Column(String(20), unique=True)
    created_by = Column(Integer, nullable=False)
    options = Column(JSON, nullable=False)
    state = Column(String(20), nullable=False, default='queued')
    requested = Column(String(20))
    total = Column(Integer)
    processed = Column(Integer, nullable=False, default=0)
    checkpoint = Column(JSON, nullable=False, default=dict)
    metrics = Column(JSON, nullable=False, default=dict)
    owner = Column(String(36))
    available_at = Column(Float, nullable=False, default=0)
    retries = Column(Integer, nullable=False, default=0)
    error = Column(String(64))
    created_at = Column(Float, nullable=False, default=time.time)
    updated_at = Column(Float, nullable=False, default=time.time, onupdate=time.time)

    __table_args__ = (Index('ix_jobs_ready', 'state', 'available_at', 'id'),)


# 保持向量及 JSON 的方言类型与正式表一致。发布只需一次 INSERT SELECT。
CHUNK_FIELDS = ('topic_summary', 'content_block', 'embedding', 'source_ids', 'session_id',
                'start_time', 'end_time', 'keywords', 'chunk_type')
drafts = Table(
    'job_chunk_drafts', Base.metadata,
    Column('job_id', Integer, primary_key=True),
    Column('stage_id', Integer, primary_key=True),
    *(Column(name, KnowledgeChunk.__table__.c[name].type) for name in CHUNK_FIELDS),
)
