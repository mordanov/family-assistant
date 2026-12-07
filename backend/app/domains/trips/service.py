from hashlib import sha256
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas.common import RecordRef
from app.api.v1.schemas.member import FamilyMember
from app.api.v1.schemas.trips import (
    PreparationItem,
    PreparationItemPatch,
    Trip,
    TripCreate,
    TripDateChange,
    TripPatch,
)
from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.domains.capture.models import CaptureRow
from app.domains.ideas.models import IdeaRow, IdeaTripLink
from app.domains.identity.content_access import ContentAccess, record_or_404
from app.domains.identity.models import ROLE_MEMBER, User
from app.domains.tasks.models import TaskRow
from app.domains.trips.models import (
    TripCaptureLink,
    TripDateChangeRow,
    TripParticipantRow,
    TripPreparationItemRow,
    TripRow,
    TripTaskLink,
)


async def page(
    db: AsyncSession,
    access: ContentAccess,
    after: UUID | None,
    limit: int,
    search: str | None = None,
) -> list[TripRow]:
    query = select(TripRow).where(
        access.visible(TripRow.family_id, TripRow.visibility, TripRow.owner_id),
        TripRow.archived_at.is_(None),
    )
    if search and (search := search.strip()):
        query = query.where(TripRow.destination.icontains(search, autoescape=True))
    if after is not None:
        query = query.where(TripRow.id < after)
    return list(await db.scalars(query.order_by(TripRow.id.desc()).limit(limit + 1)))


async def get(
    db: AsyncSession, access: ContentAccess, trip_id: UUID, *, owner_only: bool = False
) -> TripRow:
    policy = access.owned if owner_only else access.visible
    query = select(TripRow).where(
        TripRow.id == trip_id,
        TripRow.archived_at.is_(None),
        policy(TripRow.family_id, TripRow.visibility, TripRow.owner_id),
    )
    if owner_only:
        query = query.with_for_update(of=TripRow)
    return record_or_404(await db.scalar(query))


async def views(db: AsyncSession, access: ContentAccess, rows: list[TripRow]) -> list[Trip]:
    return [await view(db, access, row) for row in rows]


async def view(db: AsyncSession, access: ContentAccess, row: TripRow) -> Trip:
    participants = await db.execute(
        select(User.id, User.display_name)
        .join(TripParticipantRow, TripParticipantRow.member_id == User.id)
        .where(
            TripParticipantRow.trip_id == row.id,
            User.family_id == row.family_id,
            User.role == ROLE_MEMBER,
            User.status == "active",
        )
        .order_by(User.display_name, User.id)
    )
    preparation = await db.scalars(
        select(TripPreparationItemRow)
        .where(TripPreparationItemRow.trip_id == row.id)
        .order_by(TripPreparationItemRow.id)
    )
    ideas = await db.execute(
        select(IdeaRow)
        .join(IdeaTripLink, IdeaTripLink.idea_id == IdeaRow.id)
        .where(
            IdeaTripLink.trip_id == row.id,
            IdeaRow.archived_at.is_(None),
            access.visible(IdeaRow.family_id, IdeaRow.visibility, IdeaRow.owner_id),
        )
        .order_by(IdeaRow.id)
    )
    tasks = await db.execute(
        select(TaskRow)
        .join(TripTaskLink, TripTaskLink.task_id == TaskRow.id)
        .where(
            TripTaskLink.trip_id == row.id,
            access.visible(TaskRow.family_id, TaskRow.visibility, TaskRow.owner_id),
        )
        .order_by(TaskRow.id)
    )
    captures = await db.execute(
        select(CaptureRow)
        .join(TripCaptureLink, TripCaptureLink.capture_id == CaptureRow.id)
        .where(
            TripCaptureLink.trip_id == row.id,
            access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
        )
        .order_by(CaptureRow.id)
    )
    return Trip(
        id=row.id,
        destination=row.destination,
        start_date=row.start_date,
        end_date=row.end_date,
        visibility=row.visibility,
        participants=[
            FamilyMember(id=member_id, display_name=display_name)
            for member_id, display_name in participants
        ],
        preparation_items=[
            PreparationItem(id=item.id, name=item.name, status=item.status) for item in preparation
        ],
        ideas=[RecordRef(type="idea", id=idea.id, title=idea.title) for idea in ideas.scalars()],
        tasks=[RecordRef(type="task", id=task.id, title=task.title) for task in tasks.scalars()],
        source_captures=[
            RecordRef(
                type="capture",
                id=capture.id,
                title=capture.text or capture.url or capture.source.replace("_", " ").title(),
            )
            for capture in captures.scalars()
        ],
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def _validate_references(
    db: AsyncSession,
    access: ContentAccess,
    visibility: str,
    participant_ids: list[UUID],
    idea_ids: list[UUID],
    task_ids: list[UUID],
    capture_ids: list[UUID],
) -> None:
    if participant_ids:
        members = set(
            await db.scalars(
                select(User.id).where(
                    User.id.in_(participant_ids),
                    User.family_id == access.family_id,
                    User.role == ROLE_MEMBER,
                    User.status == "active",
                )
            )
        )
        if members != set(participant_ids):
            raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    for model, ids in (
        (IdeaRow, idea_ids),
        (TaskRow, task_ids),
        (CaptureRow, capture_ids),
    ):
        if not ids:
            continue
        query = select(model.id).where(
            model.id.in_(ids),
            access.visible(model.family_id, model.visibility, model.owner_id),
        )
        if visibility == "family":
            query = query.where(model.visibility == "family")
        if model is IdeaRow:
            query = query.where(IdeaRow.archived_at.is_(None))
        if set(await db.scalars(query)) != set(ids):
            raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")


async def _replace_links(
    db: AsyncSession,
    trip_id: UUID,
    participant_ids: list[UUID],
    preparation_names: list[str] | None,
    idea_ids: list[UUID],
    task_ids: list[UUID],
    capture_ids: list[UUID],
) -> None:
    for model in (TripParticipantRow, IdeaTripLink, TripTaskLink, TripCaptureLink):
        await db.execute(delete(model).where(model.trip_id == trip_id))
    db.add_all(TripParticipantRow(trip_id=trip_id, member_id=value) for value in participant_ids)
    if preparation_names is not None:
        desired = {name.casefold(): name for name in preparation_names}
        current = list(
            await db.scalars(
                select(TripPreparationItemRow).where(TripPreparationItemRow.trip_id == trip_id)
            )
        )
        for item in current:
            name = desired.pop(item.name.casefold(), None)
            if name is None:
                await db.delete(item)
            else:
                item.name = name
        db.add_all(TripPreparationItemRow(trip_id=trip_id, name=name) for name in desired.values())
    db.add_all(IdeaTripLink(trip_id=trip_id, idea_id=value) for value in idea_ids)
    db.add_all(TripTaskLink(trip_id=trip_id, task_id=value) for value in task_ids)
    db.add_all(TripCaptureLink(trip_id=trip_id, capture_id=value) for value in capture_ids)


async def create(
    db: AsyncSession, access: ContentAccess, key: UUID, body: TripCreate
) -> tuple[Trip, bool]:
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
        select(TripRow).where(TripRow.owner_id == access.member_id, TripRow.idempotency_key == key)
    )
    if existing is not None:
        if existing.request_hash != digest:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        return await view(db, access, existing), True
    participants = list(dict.fromkeys(body.participant_ids))
    ideas = list(dict.fromkeys(body.idea_ids))
    tasks = list(dict.fromkeys(body.task_ids))
    captures = list(dict.fromkeys(body.source_capture_ids))
    await _validate_references(db, access, body.visibility, participants, ideas, tasks, captures)
    row = TripRow(
        family_id=access.family_id,
        owner_id=access.member_id,
        created_by=access.member_id,
        destination=body.destination,
        start_date=body.start_date,
        end_date=body.end_date,
        visibility=body.visibility,
        idempotency_key=key,
        request_hash=digest,
    )
    db.add(row)
    await db.flush()
    await _replace_links(
        db,
        row.id,
        participants,
        [item.name for item in body.preparation_items],
        ideas,
        tasks,
        captures,
    )
    await db.flush()
    return await view(db, access, row), False


async def update(db: AsyncSession, access: ContentAccess, trip_id: UUID, body: TripPatch) -> Trip:
    row = await get(db, access, trip_id, owner_only=True)
    start_date = body.start_date if "start_date" in body.model_fields_set else row.start_date
    end_date = body.end_date if "end_date" in body.model_fields_set else row.end_date
    if start_date is not None and end_date is not None and end_date < start_date:
        raise ApiError(400, ErrorCode.BAD_REQUEST, "end_date must not precede start_date")
    if (start_date, end_date) != (row.start_date, row.end_date):
        db.add(
            TripDateChangeRow(
                trip_id=row.id,
                old_start_date=row.start_date,
                old_end_date=row.end_date,
                new_start_date=start_date,
                new_end_date=end_date,
                changed_by=access.member_id,
            )
        )
        row.start_date, row.end_date = start_date, end_date
    participant_ids = (
        body.participant_ids
        if "participant_ids" in body.model_fields_set
        else list(
            await db.scalars(
                select(TripParticipantRow.member_id).where(TripParticipantRow.trip_id == row.id)
            )
        )
    )
    idea_ids = (
        body.idea_ids
        if "idea_ids" in body.model_fields_set
        else list(
            await db.scalars(select(IdeaTripLink.idea_id).where(IdeaTripLink.trip_id == row.id))
        )
    )
    task_ids = (
        body.task_ids
        if "task_ids" in body.model_fields_set
        else list(
            await db.scalars(select(TripTaskLink.task_id).where(TripTaskLink.trip_id == row.id))
        )
    )
    capture_ids = (
        body.source_capture_ids
        if "source_capture_ids" in body.model_fields_set
        else list(
            await db.scalars(
                select(TripCaptureLink.capture_id).where(TripCaptureLink.trip_id == row.id)
            )
        )
    )
    participants = list(dict.fromkeys(participant_ids or []))
    ideas = list(dict.fromkeys(idea_ids or []))
    tasks = list(dict.fromkeys(task_ids or []))
    captures = list(dict.fromkeys(capture_ids or []))
    visibility = body.visibility or row.visibility
    await _validate_references(db, access, visibility, participants, ideas, tasks, captures)
    for field in ("destination", "visibility"):
        if field in body.model_fields_set:
            setattr(row, field, getattr(body, field))
    names = (
        [item.name for item in body.preparation_items or []]
        if "preparation_items" in body.model_fields_set
        else None
    )
    await _replace_links(db, row.id, participants, names, ideas, tasks, captures)
    row.updated_at = utcnow()
    await db.flush()
    return await view(db, access, row)


async def archive(db: AsyncSession, access: ContentAccess, trip_id: UUID) -> None:
    row = await get(db, access, trip_id, owner_only=True)
    row.archived_at = row.updated_at = utcnow()


async def update_preparation_item(
    db: AsyncSession,
    access: ContentAccess,
    trip_id: UUID,
    item_id: UUID,
    body: PreparationItemPatch,
) -> PreparationItem:
    trip = await get(db, access, trip_id, owner_only=True)
    item = record_or_404(
        await db.scalar(
            select(TripPreparationItemRow)
            .where(
                TripPreparationItemRow.id == item_id,
                TripPreparationItemRow.trip_id == trip.id,
            )
            .with_for_update()
        )
    )
    item.status = body.status
    await db.flush()
    return PreparationItem(id=item.id, name=item.name, status=item.status)


async def history(db: AsyncSession, access: ContentAccess, trip_id: UUID) -> list[TripDateChange]:
    row = await get(db, access, trip_id)
    changes = await db.scalars(
        select(TripDateChangeRow)
        .where(TripDateChangeRow.trip_id == row.id)
        .order_by(TripDateChangeRow.changed_at, TripDateChangeRow.id)
    )
    return [
        TripDateChange(
            id=change.id,
            old_start_date=change.old_start_date,
            old_end_date=change.old_end_date,
            new_start_date=change.new_start_date,
            new_end_date=change.new_end_date,
            changed_by=change.changed_by,
            changed_at=change.changed_at,
        )
        for change in changes
    ]
