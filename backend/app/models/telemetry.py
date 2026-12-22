"""Completed operations only. Span attributes are explicitly selected in services.telemetry."""
from sqlalchemy import BigInteger, Column, Float, Integer, JSON, String
from app.models.database import Base


class Operation(Base):
    __tablename__ = 'ai_operations'
    id = Column(Integer, primary_key=True)
    trace = Column(String(32), index=True, nullable=False)
    group_id = Column(String(64), index=True)
    started = Column(BigInteger, nullable=False, index=True)
    route = Column(String(160), nullable=False)
    status = Column(String(16), nullable=False)
    duration = Column(Float, nullable=False)
    code = Column(Integer)
    summary = Column(JSON, nullable=False)
    spans = Column(JSON, nullable=False)
