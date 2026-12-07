from hashlib import sha256
from uuid import UUID

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.api.v1.schemas.common import RecordRef
from app.api.v1.schemas.tasks import (
    Task,
    TaskAssignmentConfirmation,
    TaskCreate,
    TaskPatch,
)
from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.domains.capture.models import CaptureRow
from app.domains.ideas.models import IdeaRow, IdeaTaskLink
from app.domains.identity.content_access import ContentAccess, record_or_404
from app.domains.identity.models import ROLE_MEMBER, User
from app.domains.tasks.models import TaskCaptureLink, TaskRow, TaskTopicRow
from app.domains.trips.models import TripRow, TripTaskLink

_STATUS_TRANSITIONS = {
    "open": {"open", "in_progress", "completed", "cancelled"},
    "in_progress": {"open", "in_progress", "completed", "cancelled"},
    "completed": {"open", "completed"},
    "cancelled": {"cancelled"},
}


def _visible(access: ContentAccess) -> ColumnElement[bool]:
    active_member = (
        select(User.id)
        .where(
            User.id == access.member_id,
            User.family_id == access.family_id,
            User.role == ROLE_MEMBER,
            User.status == "active",
        )
        .exists()
    )
    return or_(
        access.visible(TaskRow.family_id, TaskRow.visibility, TaskRow.owner_id),
        and_(
            TaskRow.family_id == access.family_id,
            TaskRow.visibility == "private",
            TaskRow.assignee_id == access.member_id,
            active_member,
        ),
    )


async def page(
    db: AsyncSession, access: ContentAccess, after: UUID | None, limit: int
) -> list[TaskRow]:
    query = select(TaskRow).where(_visible(access))
    if after is not None:
        query = query.where(TaskRow.id < after)
    return list(await db.scalars(query.order_by(TaskRow.id.desc()).limit(limit + 1)))


async def get(
    db: AsyncSession,
    access: ContentAccess,
    task_id: UUID,
    *,
    owner_only: bool = False,
    lock: bool = False,
) -> TaskRow:
    policy = (
        access.owned(TaskRow.family_id, TaskRow.visibility, TaskRow.owner_id)
        if owner_only
        else _visible(access)
    )
    query = select(TaskRow).where(TaskRow.id == task_id, policy)
    if lock:
        query = query.with_for_update(of=TaskRow)
    return record_or_404(await db.scalar(query))


async def views(db: AsyncSession, access: ContentAccess, rows: list[TaskRow]) -> list[Task]:
    return [await view(db, access, row) for row in rows]


async def view(db: AsyncSession, access: ContentAccess, row: TaskRow) -> Task:
    captures = await db.execute(
        select(CaptureRow)
        .join(TaskCaptureLink, TaskCaptureLink.capture_id == CaptureRow.id)
        .where(
            TaskCaptureLink.task_id == row.id,
            access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
        )
        .order_by(CaptureRow.id)
    )
    ideas = await db.execute(
        select(IdeaRow)
        .join(IdeaTaskLink, IdeaTaskLink.idea_id == IdeaRow.id)
        .where(
            IdeaTaskLink.task_id == row.id,
            IdeaRow.archived_at.is_(None),
            access.visible(IdeaRow.family_id, IdeaRow.visibility, IdeaRow.owner_id),
        )
        .order_by(IdeaRow.id)
    )
    trips = await db.execute(
        select(TripRow)
        .join(TripTaskLink, TripTaskLink.trip_id == TripRow.id)
        .where(
            TripTaskLink.task_id == row.id,
            TripRow.archived_at.is_(None),
            access.visible(TripRow.family_id, TripRow.visibility, TripRow.owner_id),
        )
        .order_by(TripRow.id)
    )
    topics = await db.scalars(
        select(TaskTopicRow.label)
        .where(TaskTopicRow.task_id == row.id)
        .order_by(TaskTopicRow.label)
    )
    return Task(
        id=row.id,
        can_edit=row.owner_id == access.member_id,
        can_update_status=(row.owner_id == access.member_id or row.assignee_id == access.member_id),
        title=row.title,
        description=row.description,
        due_date=row.due_date,
        due_at=row.due_at,
        due_timezone=row.due_timezone,
        temporal_phrase=row.temporal_phrase,
        temporal_resolution_version=row.temporal_resolution_version,
        priority=row.priority,
        visibility=row.visibility,
        assignee_id=row.assignee_id,
        status=row.status,
        source_captures=[
            RecordRef(
                type="capture",
                id=capture.id,
                title=capture.text or capture.url or capture.source.replace("_", " ").title(),
            )
            for capture in captures.scalars()
        ],
        topics=list(topics),
        ideas=[RecordRef(type="idea", id=idea.id, title=idea.title) for idea in ideas.scalars()],
        trips=[
            RecordRef(type="trip", id=trip.id, title=trip.destination) for trip in trips.scalars()
        ],
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def _validate_links(
    db: AsyncSession,
    access: ContentAccess,
    visibility: str,
    source_capture_ids: list[UUID],
    idea_ids: list[UUID],
    trip_ids: list[UUID],
) -> None:
    for model, ids in (
        (CaptureRow, source_capture_ids),
        (IdeaRow, idea_ids),
        (TripRow, trip_ids),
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
        if model is TripRow:
            query = query.where(TripRow.archived_at.is_(None))
        if set(await db.scalars(query)) != set(ids):
            raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")


async def _validate_assignee(
    db: AsyncSession, access: ContentAccess, assignee_id: UUID | None
) -> None:
    if assignee_id is None:
        return
    member_id = await db.scalar(
        select(User.id).where(
            User.id == assignee_id,
            User.family_id == access.family_id,
            User.role == ROLE_MEMBER,
            User.status == "active",
        )
    )
    if member_id is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")


def _validate_assignment_confirmation(
    access: ContentAccess,
    task_title: str,
    assignee_id: UUID | None,
    confirmation: TaskAssignmentConfirmation | None,
) -> None:
    if assignee_id is None or assignee_id == access.member_id:
        return
    if (
        confirmation is None
        or confirmation.task_title != task_title
        or confirmation.assignee_id != assignee_id
    ):
        raise ApiError(
            409,
            ErrorCode.TASK_ASSIGNMENT_CONFIRMATION_REQUIRED,
            "Confirm the exact task title and assignee before assigning",
        )


async def _replace_links(
    db: AsyncSession,
    task_id: UUID,
    source_capture_ids: list[UUID],
    topics: list[str],
    idea_ids: list[UUID],
    trip_ids: list[UUID],
) -> None:
    await db.execute(delete(TaskCaptureLink).where(TaskCaptureLink.task_id == task_id))
    await db.execute(delete(TaskTopicRow).where(TaskTopicRow.task_id == task_id))
    await db.execute(delete(IdeaTaskLink).where(IdeaTaskLink.task_id == task_id))
    await db.execute(delete(TripTaskLink).where(TripTaskLink.task_id == task_id))
    db.add_all(
        TaskCaptureLink(task_id=task_id, capture_id=capture_id) for capture_id in source_capture_ids
    )
    db.add_all(TaskTopicRow(task_id=task_id, label=topic) for topic in topics)
    db.add_all(IdeaTaskLink(task_id=task_id, idea_id=idea_id) for idea_id in idea_ids)
    db.add_all(TripTaskLink(task_id=task_id, trip_id=trip_id) for trip_id in trip_ids)


async def create(
    db: AsyncSession, access: ContentAccess, key: UUID, body: TaskCreate
) -> tuple[Task, bool]:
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
        select(TaskRow).where(
            TaskRow.owner_id == access.member_id,
            TaskRow.idempotency_key == key,
        )
    )
    if existing is not None:
        if existing.request_hash != digest:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        return await view(db, access, existing), True
    source_ids = list(dict.fromkeys(body.source_capture_ids))
    idea_ids = list(dict.fromkeys(body.idea_ids))
    trip_ids = list(dict.fromkeys(body.trip_ids))
    await _validate_assignee(db, access, body.assignee_id)
    _validate_assignment_confirmation(
        access,
        body.title,
        body.assignee_id,
        body.assignment_confirmation,
    )
    await _validate_links(db, access, body.visibility, source_ids, idea_ids, trip_ids)
    row = TaskRow(
        family_id=access.family_id,
        owner_id=access.member_id,
        created_by=access.member_id,
        assignee_id=body.assignee_id,
        title=body.title,
        description=body.description,
        due_date=body.due_date,
        due_at=body.due_at,
        due_timezone=body.due_timezone,
        temporal_phrase=body.temporal_phrase,
        temporal_resolution_version=body.temporal_resolution_version,
        priority=body.priority,
        visibility=body.visibility,
        status="open",
        idempotency_key=key,
        request_hash=digest,
    )
    db.add(row)
    await db.flush()
    await _replace_links(
        db,
        row.id,
        source_ids,
        list(dict.fromkeys(body.topics)),
        idea_ids,
        trip_ids,
    )
    await db.flush()
    return await view(db, access, row), False


async def update(db: AsyncSession, access: ContentAccess, task_id: UUID, body: TaskPatch) -> Task:
    row = await get(db, access, task_id, lock=True)
    owner = row.owner_id == access.member_id
    assigned = row.assignee_id == access.member_id
    if not owner and (not assigned or body.model_fields_set != {"status"}):
        raise ApiError(403, ErrorCode.FORBIDDEN, "Only the owner can edit this task")
    if not owner and body.status == "cancelled":
        raise ApiError(403, ErrorCode.FORBIDDEN, "Only the owner can cancel this task")
    if owner and "assignee_id" in body.model_fields_set:
        await _validate_assignee(db, access, body.assignee_id)
        if body.assignee_id != row.assignee_id:
            _validate_assignment_confirmation(
                access,
                body.title or row.title,
                body.assignee_id,
                body.assignment_confirmation,
            )
    if body.status is not None and body.status not in _STATUS_TRANSITIONS[row.status]:
        raise ApiError(409, ErrorCode.CONFLICT, "Task status transition is not allowed")
    if owner:
        if "assignee_id" in body.model_fields_set:
            row.assignee_id = body.assignee_id
        source_ids = (
            body.source_capture_ids
            if "source_capture_ids" in body.model_fields_set
            else list(
                await db.scalars(
                    select(TaskCaptureLink.capture_id).where(TaskCaptureLink.task_id == row.id)
                )
            )
        )
        idea_ids = (
            body.idea_ids
            if "idea_ids" in body.model_fields_set
            else list(
                await db.scalars(select(IdeaTaskLink.idea_id).where(IdeaTaskLink.task_id == row.id))
            )
        )
        trip_ids = (
            body.trip_ids
            if "trip_ids" in body.model_fields_set
            else list(
                await db.scalars(select(TripTaskLink.trip_id).where(TripTaskLink.task_id == row.id))
            )
        )
        topics = (
            body.topics
            if "topics" in body.model_fields_set
            else list(
                await db.scalars(select(TaskTopicRow.label).where(TaskTopicRow.task_id == row.id))
            )
        )
        source_ids = list(dict.fromkeys(source_ids or []))
        idea_ids = list(dict.fromkeys(idea_ids or []))
        trip_ids = list(dict.fromkeys(trip_ids or []))
        topics = list(dict.fromkeys(topics or []))
        visibility = body.visibility or row.visibility
        await _validate_links(db, access, visibility, source_ids, idea_ids, trip_ids)
        for field in (
            "title",
            "description",
            "due_date",
            "due_at",
            "due_timezone",
            "temporal_phrase",
            "temporal_resolution_version",
            "priority",
            "visibility",
        ):
            if field in body.model_fields_set:
                setattr(row, field, getattr(body, field))
        if "due_at" in body.model_fields_set and body.due_at is None:
            row.due_timezone = None
            row.temporal_phrase = None
            row.temporal_resolution_version = None
        await _replace_links(db, row.id, source_ids, topics, idea_ids, trip_ids)
    if body.status is not None:
        row.status = body.status
    row.updated_at = utcnow()
    await db.flush()
    return await view(db, access, row)


async def cancel(db: AsyncSession, access: ContentAccess, task_id: UUID) -> None:
    row = await get(db, access, task_id, owner_only=True, lock=True)
    if row.status not in _STATUS_TRANSITIONS or "cancelled" not in _STATUS_TRANSITIONS[row.status]:
        raise ApiError(409, ErrorCode.CONFLICT, "Task cannot be cancelled in its current state")
    row.status = "cancelled"
    row.updated_at = utcnow()
