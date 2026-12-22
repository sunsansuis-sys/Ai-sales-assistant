"""A revision guards every persisted transition, including the result of a slow tool."""
import time
from sqlalchemy import Column, Float, Integer, String, JSON, Index
from app.models.database import Base


class AgentRun(Base):
    __tablename__ = 'agent_runs'
    id = Column(String(32), primary_key=True)
    owner = Column(Integer, nullable=False)
    revision = Column(Integer, nullable=False, default=1)
    state = Column(String(20), nullable=False)
    steps = Column(JSON, nullable=False)
    session_id = Column(String(100))
    created_at = Column(Float, default=time.time, nullable=False)
    updated_at = Column(Float, default=time.time, nullable=False)
    __table_args__ = (Index('ix_agent_history', 'owner', 'updated_at'),)
