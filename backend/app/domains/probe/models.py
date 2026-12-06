from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.infrastructure.db import Base


@dataclass(frozen=True, slots=True)
class ProbePrincipal:
    principal_id: str


@dataclass(frozen=True, slots=True)
class ProbeReceipt:
    probe_id: UUID
    persisted_at: datetime


class ProbeRecord(Base):
    __tablename__ = "probe_receipts"

    principal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    probe_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    persisted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
