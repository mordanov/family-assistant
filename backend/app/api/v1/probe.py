import hmac
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.probe.models import ProbePrincipal
from app.domains.probe.repository import ProbeRepository
from app.domains.probe.service import record_probe

PROBE_PRINCIPAL_ID = "staging-probe"

router = APIRouter(prefix="/api/v1", tags=["probe"])
_bearer = HTTPBearer(auto_error=False)


class ProbeRequest(BaseModel):
    probe_id: UUID


class ProbeResponse(BaseModel):
    probe_id: UUID
    persisted_at: datetime


def probe_principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> ProbePrincipal:
    expected = request.app.state.settings.probe_token
    if (
        credentials is None
        or expected is None
        or not hmac.compare_digest(
            credentials.credentials.encode(), expected.get_secret_value().encode()
        )
    ):
        raise HTTPException(401, "Invalid probe credential", {"WWW-Authenticate": "Bearer"})
    return ProbePrincipal(principal_id=PROBE_PRINCIPAL_ID)


async def db_session(request: Request) -> AsyncIterator[AsyncSession]:
    async for session in request.app.state.db.session():
        yield session


@router.post("/probe", response_model=ProbeResponse)
async def post_probe(
    body: ProbeRequest,
    principal: Annotated[ProbePrincipal, Depends(probe_principal)],
    session: Annotated[AsyncSession, Depends(db_session)],
) -> ProbeResponse:
    receipt = await record_probe(ProbeRepository(session), principal, body.probe_id)
    return ProbeResponse(probe_id=receipt.probe_id, persisted_at=receipt.persisted_at)
