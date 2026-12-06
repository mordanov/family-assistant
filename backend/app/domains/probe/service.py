from uuid import UUID

from app.domains.probe.models import ProbePrincipal, ProbeReceipt
from app.domains.probe.repository import ProbeRepository


async def record_probe(
    repository: ProbeRepository, principal: ProbePrincipal, probe_id: UUID
) -> ProbeReceipt:
    return await repository.get_or_insert(principal.principal_id, probe_id)
