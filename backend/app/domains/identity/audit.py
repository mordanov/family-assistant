from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.identity.models import AuditRecord

ActorType = Literal["admin", "member", "device", "system", "anonymous"]


@dataclass(frozen=True, slots=True)
class Actor:
    type: ActorType
    id: UUID | None
    label: str


SYSTEM = Actor("system", None, "system")
PENDING_DEVICE = Actor("anonymous", None, "pending device")
_SAFE_METADATA_KEYS = frozenset(
    {
        "decision",
        "device_id",
        "devices_revoked",
        "idempotency_key",
        "intent",
        "outcome",
        "scope",
        "stage",
        "user_id",
        "username_hash",
    }
)


def record(
    session: AsyncSession,
    *,
    family_id: UUID | None,
    actor: Actor,
    action: str,
    outcome: Literal["success", "failure"] = "success",
    target_type: str | None = None,
    target_id: UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Adds an audit event to the caller's transaction. Never pass secrets or content."""
    session.add(
        AuditRecord(
            family_id=family_id,
            actor_type=actor.type,
            actor_id=actor.id,
            actor_label=actor.type,
            action=action,
            outcome=outcome,
            target_type=target_type,
            target_id=target_id,
            metadata_={
                key: value
                for key, value in (metadata or {}).items()
                if key in _SAFE_METADATA_KEYS
                and isinstance(value, (str, int, bool))
                and len(str(value)) <= 100
            },
        )
    )


async def count_failures(
    session: AsyncSession,
    *,
    action: str,
    since: datetime,
    actor_id: UUID | None = None,
    metadata_match: dict[str, str] | None = None,
) -> int:
    query = select(func.count()).where(
        AuditRecord.action == action,
        AuditRecord.outcome == "failure",
        AuditRecord.occurred_at >= since,
    )
    if actor_id is not None:
        query = query.where(AuditRecord.actor_id == actor_id)
    if metadata_match:
        query = query.where(AuditRecord.metadata_.contains(metadata_match))
    return int((await session.execute(query)).scalar_one())
