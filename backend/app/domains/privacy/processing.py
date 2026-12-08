import asyncio
import json
import logging
import os
import tempfile
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from sqlalchemy import and_, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.core.config import Settings
from app.domains.capture.attachment_models import AttachmentRow
from app.domains.capture.attachments import attachment_path
from app.domains.capture.models import (
    CaptureAttachment,
    CaptureRow,
    ConversationMessage,
    ConversationRow,
)
from app.domains.google import crypto
from app.domains.google.crypto import TokenDecryptionError
from app.domains.google.models import (
    GoogleCalendarActionRow,
    GoogleCalendarEventRefRow,
    GoogleConnectionRow,
    GoogleOAuthFlowRow,
)
from app.domains.ideas.models import IdeaCaptureLink, IdeaRow, IdeaTaskLink, IdeaTripLink
from app.domains.identity.models import (
    AdminSession,
    AuditRecord,
    Device,
    Family,
    RefreshToken,
    User,
)
from app.domains.jobs import queue
from app.domains.jobs.models import Job
from app.domains.knowledge.models import CaptureEmbedding, CaptureRelationship, CaptureTopic
from app.domains.movies.models import MovieActionRow
from app.domains.notifications.models import (
    NotificationDeliveryRow,
    NotificationPreferenceRow,
    PushRegistrationRow,
    ReminderActionReceiptRow,
    ReminderRow,
)
from app.domains.privacy.models import PrivacyRequestRow
from app.domains.privacy.service import JOB_TYPE
from app.domains.recipes.models import RecipeDraftRow
from app.domains.shopping.models import ShoppingIdempotencyRow, ShoppingItemRow
from app.domains.tasks.models import TaskCaptureLink, TaskRow, TaskTopicRow
from app.domains.trips.models import (
    TripCaptureLink,
    TripDateChangeRow,
    TripParticipantRow,
    TripPreparationItemRow,
    TripRow,
    TripTaskLink,
)
from app.infrastructure.db import Database

logger = logging.getLogger("miveralta.privacy")
LEASE_SECONDS = 120
RETENTION_JOB_TYPE = "privacy.retention"


class GoogleCredentialRevoker(Protocol):
    async def revoke(self, refresh_token: str) -> None: ...


async def prune_expired_data(database: Database, settings: Settings) -> int:
    now = utcnow()
    audio_cutoff = now - timedelta(days=settings.raw_audio_retention_days)
    export_cutoff = now - timedelta(days=settings.privacy_export_retention_days)
    audit_cutoff = now - timedelta(days=settings.audit_retention_days)
    async with database.sessionmaker.begin() as db:
        audio_rows = list(
            await db.scalars(
                select(AttachmentRow)
                .join(CaptureAttachment, CaptureAttachment.attachment_id == AttachmentRow.id)
                .join(CaptureRow, CaptureRow.id == CaptureAttachment.capture_id)
                .where(
                    AttachmentRow.kind == "audio",
                    CaptureRow.status.in_(("processed", "needs_review")),
                    CaptureRow.updated_at <= audio_cutoff,
                )
                .with_for_update(of=AttachmentRow)
            )
        )
        expired_exports = list(
            await db.scalars(
                select(PrivacyRequestRow)
                .where(
                    PrivacyRequestRow.operation == "export",
                    PrivacyRequestRow.status == "completed",
                    PrivacyRequestRow.completed_at <= export_cutoff,
                )
                .with_for_update()
            )
        )
        for row in audio_rows:
            await asyncio.to_thread(
                attachment_path(settings.attachment_dir, row.id).unlink,
                missing_ok=True,
            )
        for export_row in expired_exports:
            await asyncio.to_thread(
                _remove_pending_file, settings.attachment_dir, f"export:{export_row.id}"
            )
            export_row.status = "expired"
            export_row.metadata_ = {}
        await db.execute(delete(AuditRecord).where(AuditRecord.occurred_at <= audit_cutoff))
        audio_ids = [row.id for row in audio_rows]
        if audio_ids:
            await db.execute(
                delete(CaptureAttachment).where(CaptureAttachment.attachment_id.in_(audio_ids))
            )
            await db.execute(delete(AttachmentRow).where(AttachmentRow.id.in_(audio_ids)))
        return len(audio_ids)


async def schedule_retention_once(db: AsyncSession) -> None:
    scheduled_day = utcnow().date().isoformat()
    await queue.enqueue(
        db,
        RETENTION_JOB_TYPE,
        {},
        f"{RETENTION_JOB_TYPE}:{scheduled_day}",
    )


async def process_retention_once(database: Database, settings: Settings) -> bool:
    async with database.sessionmaker.begin() as db:
        job = await queue.claim(db, RETENTION_JOB_TYPE, utcnow(), lease_seconds=LEASE_SECONDS)
        if job is None:
            return False
        if job.lease_token is None:
            raise RuntimeError("claimed retention job has no lease token")
        job_id, lease_token = job.id, job.lease_token
    try:
        await prune_expired_data(database, settings)
        async with database.sessionmaker.begin() as db:
            await queue.finish(db, job_id, lease_token, utcnow())
        return True
    except Exception as exc:
        logger.warning(
            "privacy retention failed",
            extra={"fields": {"error_type": type(exc).__name__}},
        )
        async with database.sessionmaker.begin() as db:
            await queue.finish(
                db,
                job_id,
                lease_token,
                utcnow(),
                error="privacy_retention_failed",
                retryable=True,
            )
        return True


def _dump_rows(rows: Sequence[Any]) -> list[dict[str, Any]]:
    return [
        {column.name: getattr(row, column.name) for column in row.__table__.columns} for row in rows
    ]


async def _selected(db: AsyncSession, model: Any, condition: Any) -> list[Any]:
    return list(await db.scalars(select(model).where(condition)))


async def _export_data(
    db: AsyncSession, request: PrivacyRequestRow
) -> tuple[dict[str, Any], list[AttachmentRow]]:
    user_id, family_id = request.owner_id, request.family_id
    family_export = request.scope == "family"
    if not family_export:
        user = await db.get(User, user_id)
        if user is None:
            raise RuntimeError("privacy export owner is unavailable")

    capture_condition = CaptureRow.family_id == family_id
    if family_export:
        capture_condition &= CaptureRow.visibility == "family"
    else:
        capture_condition &= CaptureRow.owner_id == user_id
    captures = await _selected(db, CaptureRow, capture_condition)
    capture_ids = [row.id for row in captures]

    conversations = (
        []
        if family_export
        else await _selected(
            db,
            ConversationRow,
            (ConversationRow.family_id == family_id) & (ConversationRow.owner_id == user_id),
        )
    )
    conversation_ids = [row.id for row in conversations]
    messages = (
        await _selected(
            db, ConversationMessage, ConversationMessage.conversation_id.in_(conversation_ids)
        )
        if conversation_ids
        else []
    )
    capture_attachments = (
        await _selected(db, CaptureAttachment, CaptureAttachment.capture_id.in_(capture_ids))
        if capture_ids
        else []
    )
    topics = (
        await _selected(db, CaptureTopic, CaptureTopic.capture_id.in_(capture_ids))
        if capture_ids
        else []
    )
    embeddings = (
        await _selected(db, CaptureEmbedding, CaptureEmbedding.capture_id.in_(capture_ids))
        if capture_ids
        else []
    )
    relationships = (
        await _selected(
            db,
            CaptureRelationship,
            and_(
                CaptureRelationship.source_capture_id.in_(capture_ids),
                CaptureRelationship.target_capture_id.in_(capture_ids),
            ),
        )
        if capture_ids
        else []
    )

    def domain_condition(model: Any) -> Any:
        family_condition = model.family_id == family_id
        if family_export:
            return family_condition & (model.visibility == "family")
        owner_condition = model.owner_id == user_id
        if hasattr(model, "created_by"):
            owner_condition |= model.created_by == user_id
        return family_condition & owner_condition

    ideas = await _selected(db, IdeaRow, domain_condition(IdeaRow))
    trips = await _selected(db, TripRow, domain_condition(TripRow))
    tasks = await _selected(db, TaskRow, domain_condition(TaskRow))
    idea_ids = [row.id for row in ideas]
    trip_ids = [row.id for row in trips]
    task_ids = [row.id for row in tasks]
    idea_capture_links = (
        await _selected(
            db,
            IdeaCaptureLink,
            and_(
                IdeaCaptureLink.idea_id.in_(idea_ids),
                IdeaCaptureLink.capture_id.in_(capture_ids),
            ),
        )
        if idea_ids and capture_ids
        else []
    )
    idea_trip_links = (
        await _selected(
            db,
            IdeaTripLink,
            and_(IdeaTripLink.idea_id.in_(idea_ids), IdeaTripLink.trip_id.in_(trip_ids)),
        )
        if idea_ids and trip_ids
        else []
    )
    idea_task_links = (
        await _selected(
            db,
            IdeaTaskLink,
            and_(IdeaTaskLink.idea_id.in_(idea_ids), IdeaTaskLink.task_id.in_(task_ids)),
        )
        if idea_ids and task_ids
        else []
    )
    trip_date_changes = (
        await _selected(db, TripDateChangeRow, TripDateChangeRow.trip_id.in_(trip_ids))
        if trip_ids
        else []
    )
    trip_participants = (
        await _selected(db, TripParticipantRow, TripParticipantRow.trip_id.in_(trip_ids))
        if trip_ids
        else []
    )
    trip_preparation = (
        await _selected(db, TripPreparationItemRow, TripPreparationItemRow.trip_id.in_(trip_ids))
        if trip_ids
        else []
    )
    trip_capture_links = (
        await _selected(
            db,
            TripCaptureLink,
            and_(
                TripCaptureLink.trip_id.in_(trip_ids),
                TripCaptureLink.capture_id.in_(capture_ids),
            ),
        )
        if trip_ids and capture_ids
        else []
    )
    trip_task_links = (
        await _selected(
            db,
            TripTaskLink,
            and_(TripTaskLink.trip_id.in_(trip_ids), TripTaskLink.task_id.in_(task_ids)),
        )
        if trip_ids and task_ids
        else []
    )
    task_capture_links = (
        await _selected(
            db,
            TaskCaptureLink,
            and_(
                TaskCaptureLink.task_id.in_(task_ids),
                TaskCaptureLink.capture_id.in_(capture_ids),
            ),
        )
        if task_ids and capture_ids
        else []
    )
    task_topics = (
        await _selected(db, TaskTopicRow, TaskTopicRow.task_id.in_(task_ids)) if task_ids else []
    )
    shopping_condition = ShoppingItemRow.family_id == family_id
    if not family_export:
        shopping_condition &= ShoppingItemRow.created_by == user_id
    shopping = await _selected(db, ShoppingItemRow, shopping_condition)
    reminder_condition = ReminderRow.family_id == family_id
    if family_export:
        reminder_condition &= ReminderRow.recipient_type == "family"
    else:
        reminder_condition &= or_(
            ReminderRow.owner_id == user_id, ReminderRow.recipient_member_id == user_id
        )
    reminders = await _selected(db, ReminderRow, reminder_condition)
    preferences = (
        []
        if family_export
        else await _selected(
            db,
            NotificationPreferenceRow,
            (NotificationPreferenceRow.family_id == family_id)
            & (NotificationPreferenceRow.member_id == user_id),
        )
    )
    recipes = (
        []
        if family_export
        else await _selected(
            db,
            RecipeDraftRow,
            (RecipeDraftRow.family_id == family_id) & (RecipeDraftRow.owner_id == user_id),
        )
    )
    movie_actions = (
        []
        if family_export
        else await _selected(
            db,
            MovieActionRow,
            (MovieActionRow.family_id == family_id) & (MovieActionRow.owner_id == user_id),
        )
    )
    google_actions = (
        []
        if family_export
        else await _selected(
            db,
            GoogleCalendarActionRow,
            (GoogleCalendarActionRow.family_id == family_id)
            & (GoogleCalendarActionRow.owner_id == user_id),
        )
    )
    google_refs = (
        []
        if family_export
        else await _selected(
            db,
            GoogleCalendarEventRefRow,
            (GoogleCalendarEventRefRow.family_id == family_id)
            & (GoogleCalendarEventRefRow.owner_id == user_id),
        )
    )
    if family_export:
        attachments = (
            (
                await db.scalars(
                    select(AttachmentRow)
                    .join(CaptureAttachment, CaptureAttachment.attachment_id == AttachmentRow.id)
                    .where(CaptureAttachment.capture_id.in_(capture_ids))
                    .distinct()
                )
            ).all()
            if capture_ids
            else []
        )
    else:
        attached = (
            list(
                await db.scalars(
                    select(AttachmentRow)
                    .join(CaptureAttachment, CaptureAttachment.attachment_id == AttachmentRow.id)
                    .where(CaptureAttachment.capture_id.in_(capture_ids))
                    .distinct()
                )
            )
            if capture_ids
            else []
        )
        orphaned = await _selected(
            db,
            AttachmentRow,
            (AttachmentRow.family_id == family_id)
            & (AttachmentRow.created_by == user_id)
            & ~select(CaptureAttachment.attachment_id)
            .where(CaptureAttachment.attachment_id == AttachmentRow.id)
            .exists(),
        )
        attachments = list({row.id: row for row in [*attached, *orphaned]}.values())

    data: dict[str, Any] = {
        "scope": request.scope,
        "family_id": family_id,
        "captures": _dump_rows(captures),
        "capture_attachments": _dump_rows(capture_attachments),
        "capture_topics": _dump_rows(topics),
        "capture_relationships": _dump_rows(relationships),
        "capture_embeddings": _dump_rows(embeddings),
        "conversations": _dump_rows(conversations),
        "conversation_messages": _dump_rows(messages),
        "ideas": _dump_rows(ideas),
        "idea_capture_links": _dump_rows(idea_capture_links),
        "idea_trip_links": _dump_rows(idea_trip_links),
        "idea_task_links": _dump_rows(idea_task_links),
        "trips": _dump_rows(trips),
        "trip_date_changes": _dump_rows(trip_date_changes),
        "trip_participants": _dump_rows(trip_participants),
        "trip_preparation_items": _dump_rows(trip_preparation),
        "trip_capture_links": _dump_rows(trip_capture_links),
        "trip_task_links": _dump_rows(trip_task_links),
        "tasks": _dump_rows(tasks),
        "task_capture_links": _dump_rows(task_capture_links),
        "task_topics": _dump_rows(task_topics),
        "shopping_items": _dump_rows(shopping),
        "reminders": _dump_rows(reminders),
        "attachments": _dump_rows(attachments),
        "recipe_drafts": _dump_rows(recipes),
        "movie_actions": _dump_rows(movie_actions),
        "google_calendar_actions": _dump_rows(google_actions),
        "google_calendar_event_refs": _dump_rows(google_refs),
    }
    if not family_export:
        user = await db.get(User, user_id)
        data["user"] = (
            {"id": user.id, "display_name": user.display_name, "created_at": user.created_at}
            if user is not None
            else None
        )
        data["notification_preferences"] = _dump_rows(preferences)
    return data, list(attachments)


async def _delete_user_data(db: AsyncSession, request: PrivacyRequestRow) -> list[str]:
    user_id, family_id = request.owner_id, request.family_id
    private_capture_ids = list(
        await db.scalars(
            select(CaptureRow.id).where(
                CaptureRow.family_id == family_id,
                CaptureRow.owner_id == user_id,
                CaptureRow.visibility == "private",
            )
        )
    )
    family_attachments = (
        select(CaptureAttachment.attachment_id)
        .join(CaptureRow, CaptureRow.id == CaptureAttachment.capture_id)
        .where(CaptureRow.family_id == family_id, CaptureRow.visibility == "family")
    )
    file_ids = list(
        await db.scalars(
            select(AttachmentRow.id).where(
                AttachmentRow.family_id == family_id,
                AttachmentRow.created_by == user_id,
                ~AttachmentRow.id.in_(family_attachments),
            )
        )
    )
    if private_capture_ids:
        await db.execute(delete(CaptureRow).where(CaptureRow.id.in_(private_capture_ids)))
    conversation_ids = select(ConversationRow.id).where(
        ConversationRow.family_id == family_id,
        ConversationRow.owner_id == user_id,
    )
    await db.execute(
        delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(conversation_ids))
    )
    await db.execute(
        delete(IdeaRow).where(
            IdeaRow.family_id == family_id,
            IdeaRow.owner_id == user_id,
            IdeaRow.visibility == "private",
        )
    )
    await db.execute(
        delete(TripRow).where(
            TripRow.family_id == family_id,
            TripRow.owner_id == user_id,
            TripRow.visibility == "private",
        )
    )
    await db.execute(
        delete(TaskRow).where(
            TaskRow.family_id == family_id,
            TaskRow.owner_id == user_id,
            TaskRow.visibility == "private",
        )
    )
    await db.execute(
        delete(ReminderRow).where(
            ReminderRow.family_id == family_id,
            or_(
                ReminderRow.owner_id == user_id,
                ReminderRow.recipient_member_id == user_id,
            ),
            ReminderRow.recipient_type == "member",
        )
    )
    await db.execute(
        delete(RecipeDraftRow).where(
            RecipeDraftRow.family_id == family_id, RecipeDraftRow.owner_id == user_id
        )
    )
    await db.execute(
        delete(GoogleOAuthFlowRow).where(
            GoogleOAuthFlowRow.family_id == family_id,
            GoogleOAuthFlowRow.owner_id == user_id,
        )
    )
    await db.execute(
        delete(MovieActionRow).where(
            MovieActionRow.family_id == family_id, MovieActionRow.owner_id == user_id
        )
    )
    await db.execute(
        delete(GoogleConnectionRow).where(
            GoogleConnectionRow.family_id == family_id, GoogleConnectionRow.owner_id == user_id
        )
    )
    await db.execute(
        delete(GoogleCalendarActionRow).where(
            GoogleCalendarActionRow.family_id == family_id,
            GoogleCalendarActionRow.owner_id == user_id,
        )
    )
    await db.execute(
        delete(GoogleCalendarEventRefRow).where(
            GoogleCalendarEventRefRow.family_id == family_id,
            GoogleCalendarEventRefRow.owner_id == user_id,
        )
    )
    await db.execute(
        delete(NotificationPreferenceRow).where(NotificationPreferenceRow.member_id == user_id)
    )
    await db.execute(delete(PushRegistrationRow).where(PushRegistrationRow.member_id == user_id))
    await db.execute(
        delete(NotificationDeliveryRow).where(
            NotificationDeliveryRow.recipient_member_id == user_id
        )
    )
    await db.execute(
        delete(ReminderActionReceiptRow).where(ReminderActionReceiptRow.member_id == user_id)
    )
    await db.execute(
        delete(ShoppingIdempotencyRow).where(ShoppingIdempotencyRow.member_id == user_id)
    )
    await db.execute(
        delete(RefreshToken).where(
            RefreshToken.device_id.in_(select(Device.id).where(Device.user_id == user_id))
        )
    )
    if file_ids:
        await db.execute(delete(AttachmentRow).where(AttachmentRow.id.in_(file_ids)))
    export_requests = list(
        await db.scalars(
            select(PrivacyRequestRow).where(
                PrivacyRequestRow.owner_id == user_id,
                PrivacyRequestRow.operation == "export",
            )
        )
    )
    for export_request in export_requests:
        export_request.status = "failed"
        export_request.failure_code = "account_deleted"
        await db.execute(delete(Job).where(Job.dedupe_key == f"{JOB_TYPE}:{export_request.id}"))
    await db.execute(
        update(AuditRecord)
        .where(AuditRecord.actor_id == user_id)
        .values(actor_label="Former member")
    )
    return [
        *[str(file_id) for file_id in file_ids],
        *[f"export:{row.id}" for row in export_requests],
    ]


async def _revoke_google_credentials(
    database: Database,
    request_id: UUID,
    provider: GoogleCredentialRevoker | None,
    settings: Settings,
) -> None:
    async with database.sessionmaker() as db:
        request = await db.get(PrivacyRequestRow, request_id)
        if (
            request is None
            or request.operation != "delete"
            or request.status not in {"pending", "processing"}
        ):
            return
        statement = select(GoogleConnectionRow.refresh_token_encrypted).where(
            GoogleConnectionRow.family_id == request.family_id
        )
        if request.scope == "user":
            statement = statement.where(GoogleConnectionRow.owner_id == request.owner_id)
        encrypted_tokens = list(await db.scalars(statement))

    refresh_tokens: list[str] = []
    for encrypted in encrypted_tokens:
        if encrypted is None:
            continue
        try:
            refresh_tokens.append(crypto.decrypt_refresh_token(settings, encrypted))
        except TokenDecryptionError:
            raise RuntimeError("Google credential cannot be decrypted for revocation") from None
    if refresh_tokens and provider is None:
        raise RuntimeError("Google credential revocation provider is unavailable")
    for refresh_token in refresh_tokens:
        assert provider is not None
        await provider.revoke(refresh_token)


async def _delete_family_data(db: AsyncSession, request: PrivacyRequestRow) -> list[str]:
    family_id = request.family_id
    attachments = list(
        await db.scalars(select(AttachmentRow.id).where(AttachmentRow.family_id == family_id))
    )
    exports = list(
        await db.scalars(
            select(PrivacyRequestRow).where(
                PrivacyRequestRow.family_id == family_id,
                PrivacyRequestRow.operation == "export",
            )
        )
    )
    for export_request in exports:
        export_request.status = "failed"
        export_request.failure_code = "family_deleted"
        await db.execute(delete(Job).where(Job.dedupe_key == f"{JOB_TYPE}:{export_request.id}"))
    await db.execute(delete(CaptureRow).where(CaptureRow.family_id == family_id))
    conversations = select(ConversationRow.id).where(ConversationRow.family_id == family_id)
    await db.execute(
        delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(conversations))
    )
    await db.execute(delete(ConversationRow).where(ConversationRow.family_id == family_id))
    await db.execute(delete(IdeaRow).where(IdeaRow.family_id == family_id))
    await db.execute(delete(TripRow).where(TripRow.family_id == family_id))
    await db.execute(delete(TaskRow).where(TaskRow.family_id == family_id))
    await db.execute(delete(ShoppingItemRow).where(ShoppingItemRow.family_id == family_id))
    await db.execute(
        delete(ShoppingIdempotencyRow).where(ShoppingIdempotencyRow.family_id == family_id)
    )
    await db.execute(delete(ReminderRow).where(ReminderRow.family_id == family_id))
    await db.execute(delete(RecipeDraftRow).where(RecipeDraftRow.family_id == family_id))
    await db.execute(delete(MovieActionRow).where(MovieActionRow.family_id == family_id))
    await db.execute(delete(GoogleOAuthFlowRow).where(GoogleOAuthFlowRow.family_id == family_id))
    await db.execute(delete(GoogleConnectionRow).where(GoogleConnectionRow.family_id == family_id))
    await db.execute(
        delete(GoogleCalendarActionRow).where(GoogleCalendarActionRow.family_id == family_id)
    )
    await db.execute(
        delete(GoogleCalendarEventRefRow).where(GoogleCalendarEventRefRow.family_id == family_id)
    )
    await db.execute(
        delete(NotificationPreferenceRow).where(NotificationPreferenceRow.family_id == family_id)
    )
    await db.execute(delete(PushRegistrationRow).where(PushRegistrationRow.family_id == family_id))
    users = list(
        await db.scalars(select(User).where(User.family_id == family_id).with_for_update())
    )
    devices = list(
        await db.scalars(
            select(Device).where(Device.user_id.in_([user.id for user in users])).with_for_update()
        )
    )
    for device in devices:
        device.status = "revoked"
        device.access_token_hash = None
        device.access_expires_at = None
    user_ids = [user.id for user in users]
    if user_ids:
        await db.execute(
            delete(RefreshToken).where(
                RefreshToken.device_id.in_(select(Device.id).where(Device.user_id.in_(user_ids)))
            )
        )
        await db.execute(
            update(AdminSession)
            .where(AdminSession.user_id.in_(user_ids))
            .values(revoked_at=utcnow())
        )
        for user in users:
            user.status = "disabled"
            user.display_name = "Former member"
            user.role = "member"
            user.username = None
            user.password_hash = None
            user.updated_at = utcnow()
    await db.execute(
        update(AuditRecord)
        .where(AuditRecord.family_id == family_id)
        .values(actor_label="Former member")
    )
    family = await db.get(Family, family_id)
    if family is not None:
        family.name = "Deleted family"
        family.timezone = "UTC"
        family.default_visibility = "private"
    if attachments:
        await db.execute(delete(AttachmentRow).where(AttachmentRow.id.in_(attachments)))
    return [
        *[str(attachment_id) for attachment_id in attachments],
        *[f"export:{row.id}" for row in exports],
    ]


def _remove_pending_file(root: Path, file_id: str) -> None:
    if file_id.startswith("export:"):
        (root / "privacy-exports" / f"{file_id.removeprefix('export:')}.zip").unlink(
            missing_ok=True
        )
    else:
        attachment_path(root, UUID(file_id)).unlink(missing_ok=True)


def _write_archive(
    path: Path, data: dict[str, Any], attachments: list[AttachmentRow], root: Path
) -> None:
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temp_path = Path(temporary.name)
    try:
        with ZipFile(temp_path, "w", compression=ZIP_DEFLATED) as archive:
            archive.writestr(
                "data.json",
                json.dumps(data, ensure_ascii=False, default=str, separators=(",", ":")),
            )
            for attachment in attachments:
                source = attachment_path(root, attachment.id)
                if source.is_file():
                    archive.write(source, f"attachments/{attachment.id}")
        os.chmod(temp_path, 0o600)
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


async def process_once(
    database: Database,
    settings: Settings,
    google_provider: GoogleCredentialRevoker | None = None,
) -> bool:
    async with database.sessionmaker.begin() as db:
        job = await queue.claim(db, JOB_TYPE, utcnow(), lease_seconds=LEASE_SECONDS)
        if job is None:
            return False
        if job.lease_token is None:
            raise RuntimeError("claimed privacy job has no lease token")
        job_id, lease_token = job.id, job.lease_token
        request_id = UUID(job.payload["request_id"])
    try:
        await _revoke_google_credentials(database, request_id, google_provider, settings)
        async with database.sessionmaker.begin() as db:
            request = await db.scalar(
                select(PrivacyRequestRow)
                .where(PrivacyRequestRow.id == request_id)
                .with_for_update()
            )
            if request is None:
                await queue.finish(db, job_id, lease_token, utcnow(), error="request_missing")
                return True
            if request.status not in {"pending", "processing"}:
                await queue.finish(db, job_id, lease_token, utcnow())
                return True
            if request.operation == "export":
                data, attachments = await _export_data(db, request)
                artifact = settings.attachment_dir / "privacy-exports" / f"{request.id}.zip"
                await asyncio.to_thread(
                    _write_archive, artifact, data, attachments, settings.attachment_dir
                )
                request.status = "completed"
                request.completed_at = utcnow()
                request.metadata_ = {"artifact": f"{request.id}.zip"}
                await queue.finish(db, job_id, lease_token, utcnow())
            else:
                if request.status == "pending":
                    request.pending_file_ids = (
                        await _delete_user_data(db, request)
                        if request.scope == "user"
                        else await _delete_family_data(db, request)
                    )
                    request.status = "processing"
        if request.operation == "delete":
            for file_id in request.pending_file_ids:
                await asyncio.to_thread(_remove_pending_file, settings.attachment_dir, file_id)
            async with database.sessionmaker.begin() as db:
                request = await db.scalar(
                    select(PrivacyRequestRow)
                    .where(PrivacyRequestRow.id == request_id)
                    .with_for_update()
                )
                if request is not None:
                    request.pending_file_ids = []
                    request.status = "completed"
                    request.completed_at = utcnow()
                await queue.finish(db, job_id, lease_token, utcnow())
        return True
    except Exception as exc:
        logger.warning(
            "privacy processing failed",
            extra={"fields": {"error_type": type(exc).__name__}},
        )
        async with database.sessionmaker.begin() as db:
            job = await queue.finish(
                db,
                job_id,
                lease_token,
                utcnow(),
                error="privacy_processing_failed",
                retryable=True,
            )
            request = await db.scalar(
                select(PrivacyRequestRow)
                .where(PrivacyRequestRow.id == request_id)
                .with_for_update()
            )
            if job is not None and job.status == "failed" and request is not None:
                request.status = "failed"
                request.failure_code = "privacy_processing_failed"
        return True
