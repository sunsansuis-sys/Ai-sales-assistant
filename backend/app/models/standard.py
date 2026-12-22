"""Editable FAQ records and a separate, unique index of published questions."""
from datetime import datetime
from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String
from app.models.database import Base


class Standard(Base):
    __tablename__ = 'business_standards'
    id = Column(Integer, primary_key=True)
    draft = Column(JSON, nullable=False)
    live = Column(JSON, nullable=True)
    revision = Column(Integer, nullable=False, default=1)
    updated = Column(DateTime, nullable=False, default=datetime.utcnow)
    __mapper_args__ = {'version_id_col': revision}


class StandardQuestion(Base):
    __tablename__ = 'standard_questions'
    phrase = Column(String(200), primary_key=True)
    standard_id = Column(Integer, ForeignKey('business_standards.id', ondelete='CASCADE'), index=True, nullable=False)
