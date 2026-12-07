from hashlib import sha256
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas.common import RecordRef
from app.api.v1.schemas.ideas import Idea, IdeaCreate, IdeaPatch
from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.domains.capture.models import CaptureRow
from app.domains.ideas.models import IdeaCaptureLink, IdeaRow, IdeaTaskLink, IdeaTripLink
from app.domains.identity.content_access import ContentAccess, record_or_404
from app.domains.identity.models import ROLE_MEMBER, User
from app.domains.tasks.models import TaskRow
from app.domains.trips.models import TripRow


async def page(
    db: AsyncSession,
    access: ContentAccess,
    after: UUID | None,
    limit: int,
    search: str | None = None,
) -> list[IdeaRow]:
    query = select(IdeaRow).where(
        access.visible(IdeaRow.family_id, IdeaRow.visibility, IdeaRow.owner_id),
        IdeaRow.archived_at.is_(None),
    )
    if search and (search := search.strip()):
        query = query.where(
            or_(
                IdeaRow.title.icontains(search, autoescape=True),
                IdeaRow.description.icontains(search, autoescape=True),
            )
        )
    if after is not None:
        query = query.where(IdeaRow.id < after)
    return list(await db.scalars(query.order_by(IdeaRow.id.desc()).limit(limit + 1)))


async def get(
    db: AsyncSession, access: ContentAccess, idea_id: UUID, *, owner_only: bool = False
) -> IdeaRow:
    policy = access.owned if owner_only else access.visible
    query = select(IdeaRow).where(
        IdeaRow.id == idea_id,
        IdeaRow.archived_at.is_(None),
        policy(IdeaRow.family_id, IdeaRow.visibility, IdeaRow.owner_id),
    )
    if owner_only:
        query = query.with_for_update(of=IdeaRow)
    return record_or_404(await db.scalar(query))


async def views(db: AsyncSession, access: ContentAccess, rows: list[IdeaRow]) -> list[Idea]:
    return [await view(db, access, row) for row in rows]


async def view(db: AsyncSession, access: ContentAccess, row: IdeaRow) -> Idea:
    source_rows = await db.execute(
        select(CaptureRow)
        .join(IdeaCaptureLink, IdeaCaptureLink.capture_id == CaptureRow.id)
        .where(
            IdeaCaptureLink.idea_id == row.id,
            access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
        )
        .order_by(CaptureRow.id)
    )
    trip_rows = await db.execute(
        select(TripRow)
        .join(IdeaTripLink, IdeaTripLink.trip_id == TripRow.id)
        .where(
            IdeaTripLink.idea_id == row.id,
            TripRow.archived_at.is_(None),
            access.visible(TripRow.family_id, TripRow.visibility, TripRow.owner_id),
        )
        .order_by(TripRow.id)
    )
    task_rows = await db.execute(
        select(TaskRow)
        .join(IdeaTaskLink, IdeaTaskLink.task_id == TaskRow.id)
        .where(
            IdeaTaskLink.idea_id == row.id,
            access.visible(TaskRow.family_id, TaskRow.visibility, TaskRow.owner_id),
        )
        .order_by(TaskRow.id)
    )
    return Idea(
        id=row.id,
        title=row.title,
        description=row.description,
        visibility=row.visibility,
        tags=row.tags,
        source_captures=[
            RecordRef(
                type="capture",
                id=capture.id,
                title=capture.text or capture.url or capture.source.replace("_", " ").title(),
            )
            for capture in source_rows.scalars()
        ],
        trips=[
            RecordRef(type="trip", id=trip.id, title=trip.destination)
            for trip in trip_rows.scalars()
        ],
        tasks=[
            RecordRef(type="task", id=task.id, title=task.title) for task in task_rows.scalars()
        ],
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def _visible_ids(
    db: AsyncSession,
    model: type[CaptureRow] | type[TripRow] | type[TaskRow],
    access: ContentAccess,
    ids: list[UUID],
    visibility: str,
) -> set[UUID]:
    if not ids:
        return set()
    query = select(model.id).where(
        model.id.in_(ids),
        access.visible(model.family_id, model.visibility, model.owner_id),
    )
    if visibility == "family":
        query = query.where(model.visibility == "family")
    if model is TripRow:
        query = query.where(TripRow.archived_at.is_(None))
    return set(await db.scalars(query))


async def _validate_links(
    db: AsyncSession,
    access: ContentAccess,
    visibility: str,
    source_capture_ids: list[UUID],
    trip_ids: list[UUID],
    task_ids: list[UUID],
) -> None:
    for model, ids in (
        (CaptureRow, source_capture_ids),
        (TripRow, trip_ids),
        (TaskRow, task_ids),
    ):
        if await _visible_ids(db, model, access, ids, visibility) != set(ids):
            raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")


async def _replace_links(
    db: AsyncSession,
    idea_id: UUID,
    source_capture_ids: list[UUID],
    trip_ids: list[UUID],
    task_ids: list[UUID],
) -> None:
    await db.execute(delete(IdeaCaptureLink).where(IdeaCaptureLink.idea_id == idea_id))
    await db.execute(delete(IdeaTripLink).where(IdeaTripLink.idea_id == idea_id))
    await db.execute(delete(IdeaTaskLink).where(IdeaTaskLink.idea_id == idea_id))
    db.add_all(IdeaCaptureLink(idea_id=idea_id, capture_id=value) for value in source_capture_ids)
    db.add_all(IdeaTripLink(idea_id=idea_id, trip_id=value) for value in trip_ids)
    db.add_all(IdeaTaskLink(idea_id=idea_id, task_id=value) for value in task_ids)


async def create(
    db: AsyncSession, access: ContentAccess, key: UUID, body: IdeaCreate
) -> tuple[Idea, bool]:
    record_or_404(
        await db.scalar(
            select(User.id)
            .where(
                User.id == access.member_id,
                User.family_id == access.family_id,
                User.role == ROLE_MEMBER,
                User.status == "active",
            )
            .with_for_update()
        )
    )
    digest = sha256(body.model_dump_json().encode()).hexdigest()
    existing = await db.scalar(
        select(IdeaRow).where(
            IdeaRow.owner_id == access.member_id,
            IdeaRow.idempotency_key == key,
        )
    )
    if existing is not None:
        if existing.request_hash != digest:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        return await view(db, access, existing), True
    captures = list(dict.fromkeys(body.source_capture_ids))
    trips = list(dict.fromkeys(body.trip_ids))
    tasks = list(dict.fromkeys(body.task_ids))
    await _validate_links(db, access, body.visibility, captures, trips, tasks)
    row = IdeaRow(
        family_id=access.family_id,
        owner_id=access.member_id,
        created_by=access.member_id,
        title=body.title,
        description=body.description,
        visibility=body.visibility,
        tags=list(dict.fromkeys(body.tags)),
        idempotency_key=key,
        request_hash=digest,
    )
    db.add(row)
    await db.flush()
    await _replace_links(db, row.id, captures, trips, tasks)
    await db.flush()
    return await view(db, access, row), False


async def update(db: AsyncSession, access: ContentAccess, idea_id: UUID, body: IdeaPatch) -> Idea:
    row = await get(db, access, idea_id, owner_only=True)
    source_capture_ids = (
        body.source_capture_ids
        if "source_capture_ids" in body.model_fields_set
        else list(
            await db.scalars(
                select(IdeaCaptureLink.capture_id).where(IdeaCaptureLink.idea_id == row.id)
            )
        )
    )
    trip_ids = (
        body.trip_ids
        if "trip_ids" in body.model_fields_set
        else list(
            await db.scalars(select(IdeaTripLink.trip_id).where(IdeaTripLink.idea_id == row.id))
        )
    )
    task_ids = (
        body.task_ids
        if "task_ids" in body.model_fields_set
        else list(
            await db.scalars(select(IdeaTaskLink.task_id).where(IdeaTaskLink.idea_id == row.id))
        )
    )
    visibility = body.visibility or row.visibility
    sources = list(dict.fromkeys(source_capture_ids or []))
    trips = list(dict.fromkeys(trip_ids or []))
    tasks = list(dict.fromkeys(task_ids or []))
    await _validate_links(db, access, visibility, sources, trips, tasks)
    for field in ("title", "description", "visibility"):
        if field in body.model_fields_set:
            setattr(row, field, getattr(body, field))
    if "tags" in body.model_fields_set:
        row.tags = list(dict.fromkeys(body.tags or []))
    await _replace_links(db, row.id, sources, trips, tasks)
    row.updated_at = utcnow()
    await db.flush()
    return await view(db, access, row)


async def archive(db: AsyncSession, access: ContentAccess, idea_id: UUID) -> None:
    row = await get(db, access, idea_id, owner_only=True)
    row.archived_at = row.updated_at = utcnow()
