from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.probe.models import ProbeReceipt, ProbeRecord


class ProbeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_or_insert(self, principal_id: str, probe_id: UUID) -> ProbeReceipt:
        inserted = await self._session.execute(
            insert(ProbeRecord)
            .values(principal_id=principal_id, probe_id=probe_id)
            .on_conflict_do_nothing(index_elements=["principal_id", "probe_id"])
            .returning(ProbeRecord.persisted_at)
        )
        persisted_at = inserted.scalar_one_or_none()
        if persisted_at is None:
            persisted_at = (
                await self._session.execute(
                    select(ProbeRecord.persisted_at).where(
                        ProbeRecord.principal_id == principal_id,
                        ProbeRecord.probe_id == probe_id,
                    )
                )
            ).scalar_one()
        await self._session.commit()
        return ProbeReceipt(probe_id=probe_id, persisted_at=persisted_at)
