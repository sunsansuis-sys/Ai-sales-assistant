"""Store original bytes separately from the public retrieval projection."""
from datetime import datetime
from sqlalchemy import Column, BigInteger, Integer, String, JSON, DateTime, LargeBinary
from sqlalchemy.orm import deferred
from app.models.database import Base


class MediaAsset(Base):
    __tablename__ = 'media_assets'
    id = Column(String(32), primary_key=True)
    fingerprint = Column(String(64), nullable=False, unique=True)
    modality = Column(String(10), nullable=False)
    mime = Column(String(32), nullable=False)
    original = deferred(Column(LargeBinary, nullable=False))
    raw_id = Column(Integer, index=True)
    session_id = Column(String(100))
    engine = Column(String(64), nullable=False)
    segments = Column(JSON, nullable=False)
    fields = Column(JSON, nullable=False)
    state = Column(String(16), nullable=False, default='draft')
    revision = Column(Integer, nullable=False, default=1)
    indexed = Column(Integer, nullable=False, default=0)
    reviewer = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class MediaCall(Base):
    """One row per provider attempt. Never store requests, transcripts or credentials."""
    __tablename__ = 'media_calls'
    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    task = Column(String(24), nullable=False)
    model = Column(String(96), nullable=False)
    outcome = Column(String(32), nullable=False)
    attempt = Column(Integer, nullable=False)
    latency_ms = Column(Integer, nullable=False)
    input_tokens = Column(Integer)
    output_tokens = Column(Integer)
    audio_ms = Column(Integer)
    cost_nano_cny = Column(BigInteger)
