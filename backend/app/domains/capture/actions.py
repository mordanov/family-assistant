from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from re import search
from typing import Any, Literal
from unicodedata import normalize
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.v1.schemas.assistant import (
    ActionDetail,
    ActionRecord,
    ActionResult,
    ActionStatus,
    ConfirmResolve,
    DoneResult,
    FailedResult,
    Failure,
    ProposedAction,
    RejectResolve,
    Resolution,
)
from app.api.v1.schemas.common import RecordRef
from app.api.v1.schemas.ideas import IdeaCreate
from app.api.v1.schemas.notifications import ReminderCreate, ReminderRecurrence
from app.api.v1.schemas.shopping import ShoppingItemCreate
from app.api.v1.schemas.tasks import TaskAssignmentConfirmation, TaskCreate, TaskPatch
from app.api.v1.schemas.trips import TripCreate
from app.core.errors import ApiError, ErrorCode
from app.core.ids import uuid7
from app.domains.capture.assistant_types import AssistantReply, ProposedIntent
from app.domains.capture.models import (
    CaptureAttachment,
    CaptureRow,
    ConversationMessage,
    ConversationRow,
    Interpretation,
    PendingInteraction,
    ProcessingRun,
)
from app.domains.ideas import service as idea_service
from app.domains.identity import audit
from app.domains.identity.content_access import ContentAccess
from app.domains.identity.models import ROLE_MEMBER, User
from app.domains.notifications import service as notification_service
from app.domains.recipes import service as recipe_service
from app.domains.recipes.client import KitchenClient
from app.domains.recipes.contracts import KitchenRecipeCreate
from app.domains.recipes.models import RecipeDraftRow
from app.domains.shopping import service as shopping_service
from app.domains.tasks import service as task_service
from app.domains.temporal import Resolution as TemporalResolution
from app.domains.trips import service as trip_service


@dataclass(frozen=True, slots=True)
class ShareRequest:
    referenced_seq: int
    locale: Literal["en", "ru"]


class ShareNote(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    intent: Literal["capture.share"] = "capture.share"
    policy: Literal["confirm-family-note-v1"] = "confirm-family-note-v1"
    target: UUID
    family: UUID
    owner: UUID
    before: Literal["private"] = "private"
    after: Literal["family"] = "family"
    revision: datetime
    note: str = Field(min_length=1)
    locale: Literal["en", "ru"]

    @property
    def summary(self) -> str:
        return (
            "Открыть эту текстовую заметку всем нынешним и будущим членам вашей семьи."
            if self.locale == "ru"
            else "Share this text note with all current and future members of your family."
        )


class TaskAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    intent: Literal["task.create"] = "task.create"
    policy: Literal["confirm-task-assignment-v1"] = "confirm-task-assignment-v1"
    family: UUID
    owner: UUID
    assignee_id: UUID
    assignee_name: str = Field(min_length=1, max_length=200)
    task: TaskCreate
    locale: Literal["en", "ru"]

    @model_validator(mode="after")
    def _assignee_matches_task(self) -> "TaskAssignment":
        if self.owner == self.assignee_id or self.task.assignee_id != self.assignee_id:
            raise ValueError("confirmation assignee must match the task assignee")
        return self

    @property
    def summary(self) -> str:
        return (
            f"Создать задачу «{self.task.title}» и назначить её {self.assignee_name}."
            if self.locale == "ru"
            else f"Create task “{self.task.title}” and assign it to {self.assignee_name}."
        )


class PrivateTaskConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    intent: Literal["task.create"] = "task.create"
    policy: Literal["confirm-private-task-v1"] = "confirm-private-task-v1"
    family: UUID
    owner: UUID
    source_capture_id: UUID
    title: str = Field(min_length=1, max_length=200)
    locale: Literal["en", "ru"]

    @property
    def summary(self) -> str:
        return (
            f"Создать личную задачу «{self.title}»?"
            if self.locale == "ru"
            else f"Create private task “{self.title}”?"
        )


class ReminderConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    intent: Literal["reminder.create"] = "reminder.create"
    policy: Literal["confirm-reminder-v1"] = "confirm-reminder-v1"
    family: UUID
    owner: UUID
    reminder: ReminderCreate
    locale: Literal["en", "ru"]

    @model_validator(mode="after")
    def _reminder_is_owner_scoped(self) -> "ReminderConfirmation":
        if (
            self.reminder.recipient_type == "member"
            and self.reminder.recipient_member_id != self.owner
        ):
            raise ValueError("private reminders must belong to their authenticated owner")
        return self

    @property
    def summary(self) -> str:
        title = self.reminder.title
        local_due = self.reminder.due_at.astimezone(ZoneInfo(self.reminder.timezone))
        recipient = "Just me" if self.reminder.recipient_type == "member" else "Family"
        if self.locale == "ru":
            recipient = "Только мне" if recipient == "Just me" else "Семье"
            return (
                f"Создать напоминание «{title}» для {recipient} "
                f"на {local_due:%d.%m.%Y %H:%M} ({self.reminder.timezone})."
            )
        return (
            f"Create reminder “{title}” for {recipient} at "
            f"{local_due:%Y-%m-%d %H:%M} ({self.reminder.timezone})."
        )


class RecipeConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    intent: Literal["recipe.save", "recipe.edit"] = "recipe.save"
    policy: Literal["confirm-recipe-v1"] = "confirm-recipe-v1"
    family: UUID
    owner: UUID
    draft_id: UUID
    idempotency_key: UUID
    recipe: KitchenRecipeCreate
    locale: Literal["en", "ru"]
    partner_recipe_id: int | None = None
    partner_version: int | None = None

    @model_validator(mode="after")
    def _partner_reference_matches_intent(self) -> "RecipeConfirmation":
        if (self.partner_recipe_id is None) != (self.partner_version is None):
            raise ValueError("recipe edit requires both partner ID and version")
        if (self.intent == "recipe.edit") != (self.partner_recipe_id is not None):
            raise ValueError("recipe edit intent must match its partner reference")
        return self

    @property
    def summary(self) -> str:
        visibility = "Family" if self.recipe.visibility == "family" else "Private"
        operation = "Update" if self.intent == "recipe.edit" else "Save"
        if self.locale == "ru":
            visibility = (
                "Семейный доступ" if self.recipe.visibility == "family" else "Личный доступ"
            )
            operation = "Обновить" if self.intent == "recipe.edit" else "Сохранить"
            target = (
                f" рецепт #{self.partner_recipe_id} (версия {self.partner_version})"
                if self.partner_recipe_id is not None
                else " рецепт"
            )
            return f"{operation}{target} «{self.recipe.title}» ({visibility}) в Family Kitchen?"
        target = (
            f" Kitchen recipe #{self.partner_recipe_id} (version {self.partner_version})"
            if self.partner_recipe_id is not None
            else ""
        )
        return (
            f"{operation} “{self.recipe.title}”{target} in Family Kitchen "
            f"with {visibility} visibility?"
        )


class StaleAction(ApiError):
    def __init__(self) -> None:
        super().__init__(409, ErrorCode.INTERACTION_STALE, "Action no longer matches confirmation")


ActionSnapshot = (
    ShareNote | TaskAssignment | PrivateTaskConfirmation | ReminderConfirmation | RecipeConfirmation
)


def snapshot(row: PendingInteraction) -> ActionSnapshot:
    if row.action_snapshot is None:
        raise ValueError("confirmation is missing its action snapshot")
    if row.action_snapshot["intent"] == "task.create":
        if row.action_snapshot.get("policy") == "confirm-private-task-v1":
            return PrivateTaskConfirmation.model_validate(row.action_snapshot)
        return TaskAssignment.model_validate(row.action_snapshot)
    if row.action_snapshot["intent"] == "reminder.create":
        return ReminderConfirmation.model_validate(row.action_snapshot)
    if row.action_snapshot["intent"] in {"recipe.save", "recipe.edit"}:
        return RecipeConfirmation.model_validate(row.action_snapshot)
    return ShareNote.model_validate(row.action_snapshot)


def preview(row: PendingInteraction) -> ProposedAction:
    action = snapshot(row)
    action_json = (
        action.model_dump_json(exclude={"partner_recipe_id", "partner_version"})
        if isinstance(action, RecipeConfirmation) and action.intent == "recipe.save"
        else action.model_dump_json()
    )
    digest = sha256(
        f"{row.id}:{row.conversation_id}:{row.expires_at.isoformat()}:{action_json}".encode()
    ).hexdigest()
    if isinstance(action, ShareNote):
        details = [
            ActionDetail(label="Заметка" if action.locale == "ru" else "Note", value=action.note),
            ActionDetail(
                label="Кому доступна" if action.locale == "ru" else "Audience",
                value="Ваша семья (была доступна только вам)"
                if action.locale == "ru"
                else "Your family (was only you)",
            ),
        ]
    elif isinstance(action, TaskAssignment):
        details = [
            ActionDetail(
                label="Задача" if action.locale == "ru" else "Task",
                value=action.task.title,
            ),
            ActionDetail(
                label="Исполнитель" if action.locale == "ru" else "Assignee",
                value=action.assignee_name,
            ),
            ActionDetail(
                label="Приоритет" if action.locale == "ru" else "Priority",
                value=action.task.priority,
            ),
            ActionDetail(
                label="Видимость" if action.locale == "ru" else "Visibility",
                value=action.task.visibility,
            ),
        ]
        if action.task.description:
            details.append(
                ActionDetail(
                    label="Описание" if action.locale == "ru" else "Description",
                    value=action.task.description,
                )
            )
        if action.task.due_date is not None:
            details.append(
                ActionDetail(
                    label="Срок" if action.locale == "ru" else "Due date",
                    value=action.task.due_date.isoformat(),
                )
            )
        if action.task.due_at is not None:
            details.append(
                ActionDetail(
                    label="Срок" if action.locale == "ru" else "Due",
                    value=(
                        f"{action.task.temporal_phrase}: {action.task.due_at.isoformat()} "
                        f"({action.task.due_timezone})"
                    ),
                )
            )
        if action.task.source_capture_ids:
            details.append(
                ActionDetail(
                    label="Источник" if action.locale == "ru" else "Source",
                    value="Текущая заметка" if action.locale == "ru" else "Current capture",
                )
            )
    elif isinstance(action, PrivateTaskConfirmation):
        details = [
            ActionDetail(label="Задача" if action.locale == "ru" else "Task", value=action.title),
            ActionDetail(
                label="Доступ" if action.locale == "ru" else "Visibility",
                value="Только мне" if action.locale == "ru" else "Private",
            ),
        ]
    elif isinstance(action, ReminderConfirmation):
        details = [
            ActionDetail(
                label="Reminder" if action.locale == "en" else "Напоминание",
                value=action.reminder.title,
            ),
            ActionDetail(
                label="When" if action.locale == "en" else "Когда",
                value=action.reminder.due_at.astimezone(
                    ZoneInfo(action.reminder.timezone)
                ).strftime("%Y-%m-%d %H:%M")
                + f" ({action.reminder.timezone})",
            ),
            ActionDetail(
                label="Recipient" if action.locale == "en" else "Получатель",
                value="Just me" if action.reminder.recipient_type == "member" else "Family",
            ),
        ]
        if action.reminder.recurrence is not None:
            recurrence = action.reminder.recurrence
            days = ", ".join(str(day) for day in recurrence.weekdays)
            details.append(
                ActionDetail(
                    label="Repeats" if action.locale == "en" else "Повтор",
                    value=(
                        recurrence.frequency
                        if recurrence.frequency == "daily"
                        else f"weekly on ISO weekdays {days}"
                    ),
                )
            )
    else:
        recipe = action.recipe
        details = [
            ActionDetail(label="Recipe" if action.locale == "en" else "Рецепт", value=recipe.title),
            ActionDetail(
                label="Visibility" if action.locale == "en" else "Доступ",
                value="Family" if recipe.visibility == "family" else "Private",
            ),
        ]
        if recipe.description:
            details.append(
                ActionDetail(
                    label="Description" if action.locale == "en" else "Описание",
                    value=recipe.description,
                )
            )
        details.extend(
            ActionDetail(
                label="Ingredient" if action.locale == "en" else "Ингредиент",
                value=" ".join(
                    part for part in (item.quantity, item.unit, item.name) if part is not None
                ),
            )
            for item in recipe.ingredients
        )
        details.extend(
            ActionDetail(
                label=f"Step {index}" if action.locale == "en" else f"Шаг {index}",
                value=step,
            )
            for index, step in enumerate(recipe.instructions, start=1)
        )
        if recipe.preparation_minutes is not None:
            details.append(
                ActionDetail(
                    label="Prep minutes" if action.locale == "en" else "Подготовка, мин",
                    value=str(recipe.preparation_minutes),
                )
            )
        if recipe.cooking_minutes is not None:
            details.append(
                ActionDetail(
                    label="Cook minutes" if action.locale == "en" else "Готовка, мин",
                    value=str(recipe.cooking_minutes),
                )
            )
        details.extend(
            ActionDetail(
                label="Category" if action.locale == "en" else "Категория",
                value=category,
            )
            for category in recipe.categories
        )
        if action.intent == "recipe.edit":
            details.append(
                ActionDetail(
                    label="Kitchen recipe" if action.locale == "en" else "Рецепт Kitchen",
                    value=f"#{action.partner_recipe_id}, version {action.partner_version}",
                )
            )
        if recipe.source_url is not None:
            details.append(
                ActionDetail(
                    label="Source" if action.locale == "en" else "Источник",
                    value=str(recipe.source_url),
                )
            )
        if recipe.attribution:
            details.append(
                ActionDetail(
                    label="Attribution" if action.locale == "en" else "Авторство",
                    value=recipe.attribution,
                )
            )
    return ProposedAction(
        intent=action.intent,
        summary=action.summary,
        action_digest=digest,
        details=details,
    )


def record_view(row: PendingInteraction, now: datetime) -> ActionRecord:
    action = snapshot(row)
    status: ActionStatus
    result: ActionResult | None = None
    if row.status == "resolved" and row.resolution and row.resolution["type"] == "confirmed":
        stored_result = row.resolution.get("action_result")
        if isinstance(stored_result, dict) and stored_result.get("type") == "failed":
            result = FailedResult.model_validate(stored_result)
            status = "failed"
        elif isinstance(stored_result, dict) and stored_result.get("type") == "done":
            result = DoneResult.model_validate(stored_result)
            status = "succeeded"
        elif isinstance(action, ShareNote):
            status = "succeeded"
            result = DoneResult(
                type="done",
                intent=action.intent,
                summary="Заметка открыта вашей семье."
                if action.locale == "ru"
                else "Text note shared with your family.",
                record=RecordRef(
                    type="capture",
                    id=action.target,
                    title="Общая заметка" if action.locale == "ru" else "Shared text note",
                ),
                undo_available=False,
            )
        elif isinstance(action, TaskAssignment):
            status = "succeeded"
            result = DoneResult(
                type="done",
                intent=action.intent,
                summary="Задача назначена." if action.locale == "ru" else "Task assigned.",
                undo_available=True,
            )
        elif isinstance(action, PrivateTaskConfirmation):
            status = "succeeded"
            result = DoneResult(
                type="done",
                intent=action.intent,
                summary="Личная задача создана."
                if action.locale == "ru"
                else "Private task created.",
                undo_available=False,
            )
        elif isinstance(action, ReminderConfirmation):
            status = "succeeded"
            result = DoneResult(
                type="done",
                intent=action.intent,
                summary="Напоминание создано." if action.locale == "ru" else "Reminder scheduled.",
                undo_available=False,
            )
        else:
            status = "succeeded"
            result = DoneResult(
                type="done",
                intent=action.intent,
                summary=(
                    "Updated in Family Kitchen."
                    if action.intent == "recipe.edit"
                    else "Saved to Family Kitchen."
                )
                if action.locale == "en"
                else (
                    "Рецепт обновлён в Family Kitchen."
                    if action.intent == "recipe.edit"
                    else "Рецепт сохранён в Family Kitchen."
                ),
                undo_available=False,
            )
    elif row.status == "resolved":
        status = "rejected"
    elif row.status == "cancelled" or row.expires_at <= now:
        status = "cancelled"
    else:
        status = "awaiting_confirmation"
    updated = (
        datetime.fromisoformat(row.resolution["resolved_at"])
        if row.resolution
        else row.cancelled_at or (row.expires_at if row.expires_at <= now else row.created_at)
    )
    return ActionRecord(
        id=row.id,
        intent=action.intent,
        summary=action.summary,
        status=status,
        interaction_id=row.id,
        result=result,
        created_at=row.created_at,
        updated_at=updated,
    )


async def list_actions(
    db: AsyncSession,
    access: ContentAccess,
    status: ActionStatus | None,
    cursor: UUID | None,
    limit: int,
    now: datetime,
) -> list[ActionRecord]:
    query = (
        select(PendingInteraction)
        .join(ConversationRow, ConversationRow.id == PendingInteraction.conversation_id)
        .where(
            ConversationRow.family_id == access.family_id,
            ConversationRow.owner_id == access.member_id,
            PendingInteraction.type == "confirmation",
        )
    )
    if status == "awaiting_confirmation":
        query = query.where(
            PendingInteraction.status == "pending", PendingInteraction.expires_at > now
        )
    elif status == "cancelled":
        query = query.where(
            (PendingInteraction.status == "cancelled")
            | ((PendingInteraction.status == "pending") & (PendingInteraction.expires_at <= now))
        )
    elif status in {"succeeded", "rejected"}:
        query = query.where(
            PendingInteraction.status == "resolved",
            PendingInteraction.resolution["type"].astext
            == ("confirmed" if status == "succeeded" else "rejected"),
        )
    elif status is not None:
        return []
    if cursor is not None:
        query = query.where(PendingInteraction.id < cursor)
    return [
        record_view(row, now)
        for row in await db.scalars(query.order_by(PendingInteraction.id.desc()).limit(limit + 1))
    ]


def _eligible(row: CaptureRow) -> bool:
    return (
        row.source == "chat_text"
        and bool(row.text)
        and row.url is None
        and row.transcript is None
        and row.visibility == "private"
        and row.status in {"processed", "needs_review"}
    )


async def stage(
    db: AsyncSession,
    access: ContentAccess,
    message: ConversationMessage,
    request: ShareRequest,
    now: datetime,
    expires_at: datetime,
) -> None:
    correction = aliased(ConversationMessage)
    note = await db.scalar(
        select(CaptureRow)
        .join(ConversationMessage, ConversationMessage.capture_id == CaptureRow.id)
        .where(
            ConversationMessage.conversation_id == message.conversation_id,
            ConversationMessage.seq == request.referenced_seq,
            ConversationMessage.role == "user",
            ConversationMessage.seq < message.seq,
            CaptureRow.conversation_id == message.conversation_id,
            CaptureRow.family_id == access.family_id,
            CaptureRow.owner_id == access.member_id,
            ~select(correction.id)
            .where(
                correction.conversation_id == message.conversation_id,
                correction.supersedes_seq == request.referenced_seq,
            )
            .exists(),
            ~select(CaptureAttachment.attachment_id)
            .where(CaptureAttachment.capture_id == CaptureRow.id)
            .exists(),
        )
    )
    if note is None or note.text is None or not _eligible(note):
        return
    action = ShareNote(
        target=note.id,
        family=access.family_id,
        owner=access.member_id,
        revision=note.updated_at,
        note=note.text,
        locale=request.locale,
    )
    row = PendingInteraction(
        id=uuid7(),
        conversation_id=message.conversation_id,
        message_id=message.id,
        type="confirmation",
        status="pending",
        prompt=action.summary,
        options=[],
        action_snapshot=action.model_dump(mode="json"),
        created_at=now,
        expires_at=expires_at,
    )
    db.add(row)
    _audit(db, access, row.id, "confirmation_required")


async def stage_assignment(
    db: AsyncSession,
    access: ContentAccess,
    message: ConversationMessage,
    action: TaskAssignment | PrivateTaskConfirmation,
    now: datetime,
    expires_at: datetime,
) -> None:
    if action.family != access.family_id or action.owner != access.member_id:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    row = PendingInteraction(
        id=uuid7(),
        conversation_id=message.conversation_id,
        message_id=message.id,
        type="confirmation",
        status="pending",
        prompt=action.summary,
        options=[],
        action_snapshot=action.model_dump(mode="json"),
        created_at=now,
        expires_at=expires_at,
    )
    db.add(row)
    _audit(db, access, row.id, "confirmation_required", intent=action.intent)


async def stage_reminder(
    db: AsyncSession,
    access: ContentAccess,
    message: ConversationMessage,
    action: ReminderConfirmation,
    now: datetime,
    expires_at: datetime,
) -> None:
    if action.family != access.family_id or action.owner != access.member_id:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    row = PendingInteraction(
        id=uuid7(),
        conversation_id=message.conversation_id,
        message_id=message.id,
        type="confirmation",
        status="pending",
        prompt=action.summary,
        options=[],
        action_snapshot=action.model_dump(mode="json"),
        created_at=now,
        expires_at=expires_at,
    )
    db.add(row)
    _audit(db, access, row.id, "confirmation_required", intent=action.intent)


async def stage_recipe(
    db: AsyncSession,
    access: ContentAccess,
    message: ConversationMessage,
    action: RecipeConfirmation,
    now: datetime,
    expires_at: datetime,
) -> PendingInteraction:
    if action.family != access.family_id or action.owner != access.member_id:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    row = PendingInteraction(
        id=uuid7(),
        conversation_id=message.conversation_id,
        message_id=message.id,
        type="confirmation",
        status="pending",
        prompt=action.summary,
        options=[],
        action_snapshot=action.model_dump(mode="json"),
        created_at=now,
        expires_at=expires_at,
    )
    db.add(row)
    _audit(db, access, row.id, "confirmation_required", intent=action.intent)
    return row


async def lock_target(
    db: AsyncSession, access: ContentAccess, row: PendingInteraction
) -> CaptureRow | None:
    action = snapshot(row)
    if isinstance(action, TaskAssignment):
        if action.family != access.family_id or action.owner != access.member_id:
            return None
        return None
    if isinstance(action, (PrivateTaskConfirmation, ReminderConfirmation)):
        if action.family != access.family_id or action.owner != access.member_id:
            return None
        target_id = (
            action.source_capture_id
            if isinstance(action, PrivateTaskConfirmation)
            else action.reminder.source_capture_id
        )
        if target_id is None:
            return None
        return await db.scalar(
            select(CaptureRow)
            .where(
                CaptureRow.id == target_id,
                CaptureRow.conversation_id == row.conversation_id,
                CaptureRow.family_id == access.family_id,
                CaptureRow.owner_id == access.member_id,
            )
            .with_for_update(of=CaptureRow)
        )
    if isinstance(action, RecipeConfirmation):
        if action.family != access.family_id or action.owner != access.member_id:
            return None
        draft = await db.scalar(
            select(RecipeDraftRow)
            .where(
                RecipeDraftRow.id == action.draft_id,
                RecipeDraftRow.family_id == access.family_id,
                RecipeDraftRow.owner_id == access.member_id,
            )
            .with_for_update()
        )
        if draft is None or draft.source_capture_id is None:
            return None
        return await db.scalar(
            select(CaptureRow)
            .where(
                CaptureRow.id == draft.source_capture_id,
                CaptureRow.conversation_id == row.conversation_id,
                CaptureRow.family_id == access.family_id,
                CaptureRow.owner_id == access.member_id,
            )
            .with_for_update(of=CaptureRow)
        )
    if action.family != access.family_id or action.owner != access.member_id:
        return None
    return await db.scalar(
        select(CaptureRow)
        .where(
            CaptureRow.id == action.target,
            CaptureRow.conversation_id == row.conversation_id,
            CaptureRow.family_id == access.family_id,
            CaptureRow.owner_id == access.member_id,
        )
        .with_for_update(of=CaptureRow)
    )


async def decide(
    db: AsyncSession,
    access: ContentAccess,
    row: PendingInteraction,
    note: CaptureRow | None,
    request: ConfirmResolve | RejectResolve,
    key: UUID,
    now: datetime,
    *,
    superseded: bool = False,
    kitchen_client: KitchenClient | None = None,
) -> Resolution:
    action = snapshot(row)
    if isinstance(request, RejectResolve):
        _audit(db, access, row.id, "rejected", key, action.intent)
        return Resolution(type="rejected", resolved_at=now)
    if not request.action_digest.isascii() or not compare_digest(
        request.action_digest, preview(row).action_digest
    ):
        raise ApiError(409, ErrorCode.INTERACTION_STALE, "Action no longer matches confirmation")
    action_result: DoneResult | FailedResult | None = None
    if isinstance(action, ShareNote):
        if (
            superseded
            or note is None
            or note.id != action.target
            or note.updated_at != action.revision
            or note.text != action.note
            or not _eligible(note)
        ):
            row.status = "cancelled"
            row.cancelled_at = now
            audit_cancellation(db, access, row.id, key)
            raise StaleAction()
        note.visibility = action.after
        note.updated_at = now
    elif isinstance(action, TaskAssignment):
        if action.family != access.family_id or action.owner != access.member_id:
            raise StaleAction()
        await task_service.create(
            db,
            access,
            uuid5(NAMESPACE_URL, f"assistant-confirm:{row.id}"),
            action.task.model_copy(
                update={
                    "assignment_confirmation": TaskAssignmentConfirmation(
                        task_title=action.task.title,
                        assignee_id=action.assignee_id,
                    )
                }
            ),
        )
    elif isinstance(action, PrivateTaskConfirmation):
        if (
            action.family != access.family_id
            or action.owner != access.member_id
            or superseded
            or note is None
            or note.id != action.source_capture_id
        ):
            raise StaleAction()
        await task_service.create(
            db,
            access,
            uuid5(NAMESPACE_URL, f"assistant-confirm:{row.id}"),
            TaskCreate(title=action.title, visibility="private", source_capture_ids=[note.id]),
        )
    elif isinstance(action, ReminderConfirmation):
        if (
            action.family != access.family_id
            or action.owner != access.member_id
            or superseded
            or (
                action.reminder.source_capture_id is not None
                and (note is None or note.id != action.reminder.source_capture_id)
            )
        ):
            raise StaleAction()
        await notification_service.create_reminder(db, access, action.reminder)
        action_result = None
    else:
        if (
            action.family != access.family_id
            or action.owner != access.member_id
            or (superseded and note is not None)
        ):
            raise StaleAction()
        if action.intent == "recipe.edit":
            if action.partner_recipe_id is None or action.partner_version is None:
                raise StaleAction()
            draft = await recipe_service.edit_saved_draft(
                db,
                access,
                action.draft_id,
                action.recipe,
                partner_recipe_id=action.partner_recipe_id,
                partner_version=action.partner_version,
                client=kitchen_client,
            )
        else:
            draft = await recipe_service.save_draft(
                db, access, action.draft_id, action.recipe, client=kitchen_client
            )
        if draft.status == "saved":
            action_result = DoneResult(
                type="done",
                intent=action.intent,
                summary=(
                    "Updated in Family Kitchen."
                    if action.intent == "recipe.edit"
                    else "Saved to Family Kitchen."
                )
                if action.locale == "en"
                else (
                    "Рецепт обновлён в Family Kitchen."
                    if action.intent == "recipe.edit"
                    else "Рецепт сохранён в Family Kitchen."
                ),
                undo_available=False,
            )
        else:
            action_result = FailedResult(
                type="failed",
                intent=action.intent,
                summary="Not saved.",
                failure=Failure(
                    code=draft.failure_code or "kitchen_unavailable",
                    message=(
                        "Not saved. Retry when Family Kitchen is available."
                        if draft.failure_code != "version_conflict"
                        else "Not saved. Refresh the recipe before retrying."
                    ),
                    retryable=draft.failure_code
                    not in {"version_conflict", "kitchen_unauthorized", "kitchen_rejected"},
                ),
            )
    _audit(db, access, row.id, "confirmed", key, action.intent)
    if isinstance(action_result, FailedResult):
        _audit(db, access, row.id, "failed", key, action.intent)
    else:
        _audit(db, access, row.id, "succeeded", key, action.intent)
    return Resolution(type="confirmed", resolved_at=now, action_result=action_result)


def audit_cancellation(
    db: AsyncSession,
    access: ContentAccess,
    action_id: UUID,
    key: UUID | None = None,
) -> None:
    _audit(db, access, action_id, "cancelled", key)


def _normalize_action_text(value: str) -> str:
    return " ".join(normalize("NFKC", value).split()).casefold()


def _domain_action_key(capture_id: UUID, intent: ProposedIntent) -> UUID:
    # Keep action identity stable across extraction order; services hash the full request body.
    canonical_phrase = _normalize_action_text(intent.source_phrase)
    identity = f"capture-domain:{capture_id}:{intent.intent}:{canonical_phrase}"
    return uuid5(NAMESPACE_URL, identity)


def _completion_outcome(
    intent: ProposedIntent,
    normalized_target: str,
    target_id: UUID | None,
    result: str,
    summary: str,
    requires_clarification: bool,
) -> dict[str, Any]:
    return {
        "intent": intent.intent,
        "normalized_target": normalized_target,
        "target_id": str(target_id) if target_id else None,
        "result": result,
        "summary": summary,
        "requires_clarification": requires_clarification,
    }


async def _previous_completion_outcomes(
    db: AsyncSession,
    access: ContentAccess,
    capture_id: UUID,
    current_run_id: UUID,
) -> dict[str, dict[str, Any]]:
    rows = await db.execute(
        select(Interpretation.result)
        .join(ProcessingRun, ProcessingRun.id == Interpretation.run_id)
        .join(CaptureRow, CaptureRow.id == ProcessingRun.capture_id)
        .where(
            ProcessingRun.capture_id == capture_id,
            ProcessingRun.id != current_run_id,
            access.owned(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
        )
        .order_by(ProcessingRun.number.desc())
    )
    previous: dict[str, dict[str, Any]] = {}
    for result in rows.scalars():
        stored = result.get("domain_action_outcomes")
        if not isinstance(stored, dict):
            continue
        for key, outcome in stored.items():
            if key not in previous and isinstance(outcome, dict):
                previous[key] = outcome
    return previous


async def execute_domain_intents(
    db: AsyncSession,
    access: ContentAccess,
    message: ConversationMessage,
    capture: CaptureRow,
    intents: tuple[ProposedIntent, ...],
    temporal: tuple[TemporalResolution | None, ...],
    now: datetime,
    expires_at: datetime,
    current_run_id: UUID,
) -> tuple[AssistantReply, bool, dict[str, dict[str, Any]]] | None:
    supported = {
        "idea.create",
        "trip.create",
        "task.create",
        "task.complete",
        "shopping.add",
        "shopping.complete",
        "reminder.create",
        "movie.add",
        "recipe.save",
    }
    relevant = [
        (index, intent) for index, intent in enumerate(intents) if intent.intent in supported
    ]
    if not relevant:
        return None

    source = await db.scalar(
        select(CaptureRow).where(
            CaptureRow.id == capture.id,
            access.owned(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
        )
    )
    if source is None:
        return AssistantReply("Could not verify the source capture."), True, {}
    russian = bool(search(r"[А-Яа-яЁё]", source.text or ""))
    locale: Literal["en", "ru"] = "ru" if russian else "en"
    assignments: list[TaskAssignment] = []
    reminder_confirmations: list[ReminderConfirmation] = []
    recipe_confirmations: list[RecipeConfirmation] = []
    questions: list[str] = []
    summaries: list[str] = []
    fully_executed = len(relevant) == len(intents)
    completion_intents = any(
        intent.intent in {"task.complete", "shopping.complete"} for _, intent in relevant
    )
    previous_outcomes = (
        await _previous_completion_outcomes(db, access, capture.id, current_run_id)
        if completion_intents
        else {}
    )
    action_outcomes: dict[str, dict[str, Any]] = {}

    async def active_members() -> list[tuple[UUID, str]]:
        return list(
            await db.execute(
                select(User.id, User.display_name).where(
                    User.family_id == access.family_id,
                    User.role == ROLE_MEMBER,
                    User.status == "active",
                )
            )
        )

    for index, intent in relevant:
        key = _domain_action_key(capture.id, intent)
        action_key = str(key)
        is_completion = intent.intent in {"task.complete", "shopping.complete"}
        normalized_target = _normalize_action_text(intent.target or intent.subject)
        if is_completion:
            previous = previous_outcomes.get(action_key)
            if previous is not None:
                if (
                    previous.get("intent") != intent.intent
                    or previous.get("normalized_target") != normalized_target
                    or not isinstance(previous.get("summary"), str)
                    or not isinstance(previous.get("requires_clarification"), bool)
                ):
                    raise ApiError(
                        409,
                        ErrorCode.IDEMPOTENCY_KEY_REUSED,
                        "Idempotency key already used",
                    )
                if previous["requires_clarification"]:
                    questions.append(previous["summary"])
                    fully_executed = False
                else:
                    summaries.append(previous["summary"])
                action_outcomes[action_key] = previous
                continue
        if intent.confidence < 0.8:
            questions.append(
                "Уточните, пожалуйста, это именно то действие?"
                if russian
                else "Could you confirm what action you mean?"
            )
            fully_executed = False
            if is_completion:
                action_outcomes[action_key] = _completion_outcome(
                    intent,
                    normalized_target,
                    None,
                    "clarification",
                    questions[-1],
                    True,
                )
            continue
        resolution = temporal[index] if index < len(temporal) else None
        visibility = intent.visibility or (
            "family"
            if intent.intent in {"idea.create", "trip.create"} and source.visibility == "family"
            else "private"
        )
        if source.visibility != "family" and visibility == "family":
            visibility = "private"

        if intent.intent == "movie.add":
            summaries.append(
                (
                    f"Open Movies from the menu to search “{intent.subject}”, choose the exact "
                    "film or series, and confirm the add. I haven't added it yet."
                )
                if not russian
                else (
                    f"Откройте раздел «Фильмы» в меню, найдите «{intent.subject}», выберите "
                    "точный вариант и подтвердите добавление. Пока ничего не добавлено."
                )
            )
        elif intent.intent == "idea.create":
            trip_ids: list[UUID] = []
            if intent.trip_reference:
                trips = await trip_service.page(db, access, None, 100)
                trip_matches = [
                    trip
                    for trip in trips
                    if trip.destination.casefold() == intent.trip_reference.casefold()
                ]
                if len(trips) <= 100 and len(trip_matches) == 1:
                    trip_ids = [trip_matches[0].id]
                elif len(trips) > 100 or len(trip_matches) > 1:
                    questions.append(
                        f"К какой поездке относится «{intent.trip_reference}»?"
                        if russian
                        else f"Which trip does “{intent.trip_reference}” refer to?"
                    )
                    fully_executed = False
                    continue
            await idea_service.create(
                db,
                access,
                key,
                IdeaCreate(
                    title=intent.subject,
                    description=intent.detail,
                    visibility=visibility,
                    source_capture_ids=[capture.id],
                    trip_ids=trip_ids,
                ),
            )
            summaries.append("Идея добавлена." if russian else "Idea saved.")
        elif intent.intent == "trip.create":
            member_rows = await active_members()
            participant_ids: list[UUID] = []
            invalid_participant = False
            for name in intent.participant_names or []:
                member_matches = [
                    member_id
                    for member_id, display_name in member_rows
                    if display_name.casefold() == name.casefold()
                ]
                if len(member_matches) != 1:
                    questions.append(
                        f"Кого из членов семьи добавить в поездку («{name}»)?"
                        if russian
                        else f"Which family member named “{name}” should join the trip?"
                    )
                    fully_executed = False
                    invalid_participant = True
                    break
                participant_ids.append(member_matches[0])
            if invalid_participant:
                continue
            start_date = end_date = None
            if intent.temporal_phrase:
                if resolution is None or resolution.kind not in {"date", "range", "instant"}:
                    questions.append(
                        "Уточните даты поездки." if russian else "Could you clarify the trip dates?"
                    )
                    fully_executed = False
                    continue
                start_date = resolution.local_date
                end_date = (
                    resolution.end_date - timedelta(days=1)
                    if resolution.kind == "range" and resolution.end_date
                    else start_date
                )
            await trip_service.create(
                db,
                access,
                key,
                TripCreate(
                    destination=intent.destination or intent.subject,
                    start_date=start_date,
                    end_date=end_date,
                    visibility=visibility,
                    participant_ids=participant_ids,
                    source_capture_ids=[capture.id],
                ),
            )
            summaries.append("Поездка добавлена." if russian else "Trip saved.")
        elif intent.intent == "task.create":
            assignee_id = None
            assignee_name = None
            if intent.assignee_name:
                assignee_matches = [
                    (member_id, name)
                    for member_id, name in await active_members()
                    if name.casefold() == intent.assignee_name.casefold()
                ]
                if len(assignee_matches) != 1:
                    questions.append(
                        f"Кому назначить задачу («{intent.assignee_name}»)?"
                        if russian
                        else (
                            f"Which active family member named “{intent.assignee_name}” "
                            "should I assign it to?"
                        )
                    )
                    fully_executed = False
                    continue
                assignee_id, assignee_name = assignee_matches[0]
            due_date = due_at = due_timezone = temporal_phrase = temporal_version = None
            if intent.temporal_phrase:
                if resolution is None or resolution.kind not in {"date", "instant"}:
                    questions.append(
                        "Уточните срок задачи."
                        if russian
                        else "Could you clarify the task due date or time?"
                    )
                    fully_executed = False
                    continue
                if resolution.kind == "date":
                    due_date = resolution.local_date
                else:
                    due_at = resolution.instant
                    due_timezone = resolution.timezone
                    temporal_phrase = resolution.original
                    temporal_version = resolution.version
            task = TaskCreate(
                title=intent.subject,
                description=intent.detail,
                due_date=due_date,
                due_at=due_at,
                due_timezone=due_timezone,
                temporal_phrase=temporal_phrase,
                temporal_resolution_version=temporal_version,
                priority=intent.priority or "normal",
                visibility=visibility,
                assignee_id=assignee_id,
                source_capture_ids=[capture.id],
            )
            if assignee_id is not None and assignee_id != access.member_id:
                assignments.append(
                    TaskAssignment(
                        family=access.family_id,
                        owner=access.member_id,
                        assignee_id=assignee_id,
                        assignee_name=assignee_name or intent.assignee_name or "",
                        task=task,
                        locale=locale,
                    )
                )
            else:
                await task_service.create(db, access, key, task)
                summaries.append("Задача добавлена." if russian else "Task saved.")
        elif intent.intent == "reminder.create":
            if resolution is None or resolution.kind != "instant" or resolution.instant is None:
                questions.append(
                    "Уточните дату и время напоминания."
                    if russian
                    else "Could you clarify the reminder date and time?"
                )
                fully_executed = False
                continue
            recurrence = None
            if intent.recurrence_frequency is not None:
                recurrence = ReminderRecurrence(
                    frequency=intent.recurrence_frequency,
                    weekdays=intent.recurrence_weekdays or [],
                )
            recipient_type = intent.recipient_type or "family"
            request = ReminderCreate(
                title=intent.subject,
                due_at=resolution.instant,
                timezone=resolution.timezone,
                recipient_type=recipient_type,
                recipient_member_id=access.member_id if recipient_type == "member" else None,
                recurrence=recurrence,
                source_capture_id=capture.id,
            )
            reminder_confirmations.append(
                ReminderConfirmation(
                    family=access.family_id,
                    owner=access.member_id,
                    reminder=request,
                    locale=locale,
                )
            )
        elif intent.intent == "recipe.save":
            title = intent.subject.strip()
            if not title:
                questions.append(
                    "Как называется рецепт?" if russian else "What is the recipe title?"
                )
                fully_executed = False
                continue
            recipe = KitchenRecipeCreate(
                title=title,
                description=intent.detail,
                ingredients=intent.recipe_ingredients or [],
                instructions=intent.recipe_instructions or [],
                preparation_minutes=intent.recipe_prep_minutes,
                cooking_minutes=intent.recipe_cook_minutes,
                categories=intent.recipe_categories or [],
                visibility=intent.visibility or "private",
                source_url=intent.recipe_source_url,
                attribution=intent.recipe_attribution,
            )
            draft = await recipe_service.create_draft(
                db,
                access,
                recipe,
                source_capture_id=capture.id,
                source_url=str(recipe.source_url) if recipe.source_url else None,
                idempotency_key=key,
            )
            incomplete = []
            if not recipe.ingredients:
                incomplete.append("ingredients")
            if not recipe.instructions:
                incomplete.append("instructions")
            if incomplete:
                question = (
                    "Уточните ингредиенты и шаги приготовления."
                    if russian
                    else "Please provide the ingredients and preparation steps."
                )
                questions.append(question)
                fully_executed = False
                continue
            recipe_confirmations.append(
                RecipeConfirmation(
                    family=access.family_id,
                    owner=access.member_id,
                    draft_id=draft.id,
                    idempotency_key=draft.idempotency_key,
                    recipe=recipe,
                    locale=locale,
                )
            )
        elif intent.intent == "task.complete":
            target = intent.target or intent.subject
            tasks = await task_service.page(db, access, None, 100)
            task_matches = [
                task
                for task in tasks
                if task.title.casefold() == target.casefold()
                and task.status in {"open", "in_progress"}
                and (task.owner_id == access.member_id or task.assignee_id == access.member_id)
            ]
            if len(task_matches) != 1 or len(tasks) > 100:
                completed_tasks = [
                    task
                    for task in tasks
                    if task.title.casefold() == target.casefold()
                    and task.status == "completed"
                    and (task.owner_id == access.member_id or task.assignee_id == access.member_id)
                ]
                if len(tasks) <= 100 and completed_tasks and not task_matches:
                    summary = "Задача уже выполнена." if russian else "Task already completed."
                    summaries.append(summary)
                    target_id = completed_tasks[0].id if len(completed_tasks) == 1 else None
                    action_outcomes[action_key] = _completion_outcome(
                        intent, normalized_target, target_id, "already_completed", summary, False
                    )
                    continue
                question = (
                    f"Какую задачу «{target}» отметить выполненной?"
                    if russian
                    else f"Which “{target}” task should I mark complete?"
                )
                questions.append(question)
                fully_executed = False
                action_outcomes[action_key] = _completion_outcome(
                    intent, normalized_target, None, "clarification", question, True
                )
                continue
            await task_service.update(db, access, task_matches[0].id, TaskPatch(status="completed"))
            summary = "Задача выполнена." if russian else "Task completed."
            summaries.append(summary)
            action_outcomes[action_key] = _completion_outcome(
                intent,
                normalized_target,
                task_matches[0].id,
                "completed",
                summary,
                False,
            )
        elif intent.intent == "shopping.add":
            try:
                await shopping_service.add(
                    db,
                    access,
                    key,
                    ShoppingItemCreate(
                        name=intent.subject,
                        quantity=intent.quantity or 1,
                        unit=intent.unit,
                        category=intent.category,
                        source_capture_id=capture.id if source.visibility == "family" else None,
                    ),
                )
            except ApiError as exc:
                if exc.code != ErrorCode.SHOPPING_UNIT_CONFLICT:
                    raise
                questions.append(
                    f"Для «{intent.subject}» уже есть другой формат количества. Какой выбрать?"
                    if russian
                    else (
                        f"“{intent.subject}” is already listed with a different unit. "
                        "Which unit should I use?"
                    )
                )
                fully_executed = False
                continue
            summaries.append(
                "Добавлено в список покупок." if russian else "Added to shopping list."
            )
        else:
            target = intent.target or intent.subject
            listing = await shopping_service.list_items(db, access)
            item_matches = [
                item
                for item in listing.items
                if item.name.casefold() == target.casefold() and item.status == "active"
            ]
            if len(item_matches) != 1:
                purchased_items = [
                    item
                    for item in listing.items
                    if item.name.casefold() == target.casefold() and item.status == "purchased"
                ]
                if purchased_items and not item_matches:
                    summary = "Уже куплено." if russian else "Already purchased."
                    summaries.append(summary)
                    target_id = purchased_items[0].id if len(purchased_items) == 1 else None
                    action_outcomes[action_key] = _completion_outcome(
                        intent, normalized_target, target_id, "already_purchased", summary, False
                    )
                    continue
                question = (
                    f"Какую позицию «{target}» отметить купленной?"
                    if russian
                    else f"Which “{target}” item should I mark purchased?"
                )
                questions.append(question)
                fully_executed = False
                action_outcomes[action_key] = _completion_outcome(
                    intent, normalized_target, None, "clarification", question, True
                )
                continue
            await shopping_service.purchase(db, access, item_matches[0].id)
            summary = "Отмечено купленным." if russian else "Marked as purchased."
            summaries.append(summary)
            action_outcomes[action_key] = _completion_outcome(
                intent,
                normalized_target,
                item_matches[0].id,
                "purchased",
                summary,
                False,
            )

    if questions:
        text = " ".join([*summaries, questions[0]])
        reply = AssistantReply(text, asks=True)
    elif recipe_confirmations:
        reply = AssistantReply(" ".join([*summaries, recipe_confirmations[0].summary]))
    elif reminder_confirmations:
        reply = AssistantReply(" ".join([*summaries, reminder_confirmations[0].summary]))
    elif assignments:
        reply = AssistantReply(" ".join([*summaries, assignments[0].summary]))
    elif summaries:
        reply = AssistantReply(" ".join(summaries))
    else:
        reply = AssistantReply("I need a little more detail.", asks=True)

    if assignments:
        from app.domains.capture import conversation

        if not questions:
            message.text = reply.text
            await stage_assignment(db, access, message, assignments[0], now, expires_at)
            additional_assignments = assignments[1:]
        else:
            additional_assignments = assignments
        for assignment in additional_assignments:
            assignment_message = await conversation.append(
                db, capture, "assistant", assignment.summary
            )
            await stage_assignment(db, access, assignment_message, assignment, now, expires_at)
    if reminder_confirmations:
        from app.domains.capture import conversation

        if not questions and not assignments:
            message.text = reply.text
            await stage_reminder(db, access, message, reminder_confirmations[0], now, expires_at)
            additional_reminders = reminder_confirmations[1:]
        else:
            additional_reminders = reminder_confirmations
        for reminder in additional_reminders:
            reminder_message = await conversation.append(db, capture, "assistant", reminder.summary)
            await stage_reminder(db, access, reminder_message, reminder, now, expires_at)
    if recipe_confirmations:
        from app.domains.capture import conversation

        if not questions and not assignments and not reminder_confirmations:
            message.text = reply.text
            await stage_recipe(db, access, message, recipe_confirmations[0], now, expires_at)
            additional_recipes = recipe_confirmations[1:]
        else:
            additional_recipes = recipe_confirmations
        for recipe_confirmation in additional_recipes:
            recipe_message = await conversation.append(
                db, capture, "assistant", recipe_confirmation.summary
            )
            await stage_recipe(db, access, recipe_message, recipe_confirmation, now, expires_at)
    return (
        reply,
        not fully_executed
        or bool(questions)
        or bool(assignments)
        or bool(reminder_confirmations)
        or bool(recipe_confirmations),
        action_outcomes,
    )


def _audit(
    db: AsyncSession,
    access: ContentAccess,
    action_id: UUID,
    decision: str,
    key: UUID | None = None,
    intent: str = "capture.share",
) -> None:
    audit.record(
        db,
        family_id=access.family_id,
        actor=audit.Actor("member", access.member_id, "member"),
        action=f"assistant_action.{decision}",
        target_type="assistant_action",
        target_id=action_id,
        metadata={"intent": intent, **({"idempotency_key": str(key)} if key else {})},
    )
