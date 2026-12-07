from datetime import datetime
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utcnow
from app.core.ids import uuid7
from app.infrastructure.db import Base

EMBEDDING_DIMENSIONS = 1536


class CaptureEmbedding(Base):
    __tablename__ = "capture_embeddings"
    __table_args__ = (
        CheckConstraint(f"dimensions = {EMBEDDING_DIMENSIONS}", name="dimensions"),
        Index(
            "ix_capture_embeddings_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    capture_id: Mapped[UUID] = mapped_column(
        ForeignKey("captures.id", ondelete="CASCADE"), primary_key=True
    )
    model: Mapped[str] = mapped_column(String(64), primary_key=True)
    dimensions: Mapped[int] = mapped_column(Integer)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CaptureTopic(Base):
    __tablename__ = "capture_topics"

    capture_id: Mapped[UUID] = mapped_column(
        ForeignKey("captures.id", ondelete="CASCADE"), primary_key=True
    )
    label: Mapped[str] = mapped_column(String(64), primary_key=True)
    model: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CaptureRelationship(Base):
    __tablename__ = "capture_relationships"
    __table_args__ = (
        UniqueConstraint(
            "source_capture_id",
            "target_capture_id",
            "relation_type",
            name="uq_capture_relationships_identity",
        ),
        CheckConstraint(
            "relation_type IN ('related_to', 'part_of', 'follows')", name="relation_type"
        ),
        CheckConstraint("target_seq < source_seq", name="sequence_order"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence"),
        CheckConstraint("provenance IN ('ai_inferred', 'user_stated')", name="provenance"),
        CheckConstraint("status IN ('pending', 'accepted', 'rejected', 'expired')", name="status"),
        Index("ix_capture_relationships_family_status", "family_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid7)
    family_id: Mapped[UUID] = mapped_column(ForeignKey("families.id"))
    source_capture_id: Mapped[UUID] = mapped_column(ForeignKey("captures.id", ondelete="CASCADE"))
    target_capture_id: Mapped[UUID] = mapped_column(ForeignKey("captures.id", ondelete="CASCADE"))
    source_seq: Mapped[int]
    target_seq: Mapped[int]
    relation_type: Mapped[str] = mapped_column(String(32))
    rationale: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    provenance: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(10), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
