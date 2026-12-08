"""Member (Android) API. Routes still calling not_implemented() are contract stubs."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from re import search as re_search
from typing import Annotated, Literal
from uuid import UUID, uuid5

import httpx
from fastapi import APIRouter, File, Form, Query, Request, Response, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy import select

from app.api.v1.deps import (
    AppSettings,
    DbSession,
    Member,
    MemberContent,
    PollToken,
    client_ip,
    decode_cursor,
    encode_cursor,
    rate_limit,
)
from app.api.v1.schemas.assistant import (
    ActionRecord,
    ActionStatus,
    Attachment,
    AttachmentKind,
    Capture,
    CaptureCreate,
    CapturePatch,
    CaptureStatus,
    Conversation,
    IntegrationStatus,
    Interaction,
    InteractionStatus,
    Message,
    RelationshipResolveRequest,
    RelationshipSuggestion,
    ResolveRequest,
    SearchHit,
    SearchRequest,
)
from app.api.v1.schemas.common import ERROR_RESPONSES, Page
from app.api.v1.schemas.ideas import Idea, IdeaCreate, IdeaPatch
from app.api.v1.schemas.member import (
    DeviceSession,
    DeviceSummary,
    EnrollmentChallenge,
    EnrollmentCreateRequest,
    EnrollmentStatusResponse,
    FamilyMember,
    FamilySettings,
    FamilySummary,
    Me,
    RefreshRequest,
    UserSummary,
)
from app.api.v1.schemas.recipes import RecipeDraftView, RecipeRefreshView
from app.api.v1.schemas.shopping import (
    ShoppingItem,
    ShoppingItemCreate,
    ShoppingItemPatch,
    ShoppingList,
)
from app.api.v1.schemas.tasks import Task, TaskCreate, TaskPatch
from app.api.v1.schemas.trips import (
    PreparationItem,
    PreparationItemPatch,
    Trip,
    TripCreate,
    TripDateChange,
    TripPatch,
)
from app.api.v1.security import (
    Cursor,
    IdempotencyKey,
    Limit,
)
from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.domains.capture import actions, attachments, conversation
from app.domains.capture import service as captures
from app.domains.capture.models import CaptureRow
from app.domains.google import service as google_service
from app.domains.ideas import service as ideas
from app.domains.identity import enrollment, models, sessions
from app.domains.knowledge import embeddings as knowledge_embeddings
from app.domains.knowledge import relationships as knowledge_relationships
from app.domains.knowledge import search as knowledge_search
from app.domains.privacy import service as privacy_service
from app.domains.privacy.contracts import (
    PrivacyRequestConfirm,
    PrivacyRequestCreate,
    PrivacyRequestView,
    PrivacyUsage,
)
from app.domains.recipes import service as recipe_service
from app.domains.recipes.client import (
    FamilyKitchenClient,
    KitchenClient,
    KitchenClientError,
)
from app.domains.recipes.contracts import KitchenRecipeCreate, KitchenRecipeRef
from app.domains.shopping import service as shopping
from app.domains.tasks import service as tasks
from app.domains.trips import service as trips
from app.infrastructure.openai_capture import OpenAIEmbedding

router = APIRouter(prefix="/api/v1", responses=ERROR_RESPONSES)


@asynccontextmanager
async def _kitchen_client(
    request: Request, settings: AppSettings
) -> AsyncIterator[KitchenClient | None]:
    injected = getattr(request.app.state, "kitchen_client", None)
    if injected is not None:
        yield injected
        return
    if settings.family_kitchen_base_url is None or settings.family_kitchen_token is None:
        yield None
        return
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        yield FamilyKitchenClient(
            str(settings.family_kitchen_base_url),
            settings.family_kitchen_token.get_secret_value(),
            client,
        )


# --- Family domains --------------------------------------------------------------------------


@router.get("/ideas", tags=["ideas"], response_model=Page[Idea])
async def list_ideas(
    access: MemberContent,
    db: DbSession,
    cursor: Cursor = None,
    limit: Limit = 50,
    q: Annotated[str | None, Query(max_length=160)] = None,
) -> Page[Idea]:
    rows = await ideas.page(db, access, decode_cursor(cursor), limit, q)
    page = rows[:limit]
    return Page(
        items=await ideas.views(db, access, page),
        next_cursor=encode_cursor(page[-1].id) if len(rows) > limit and page else None,
    )


@router.post(
    "/ideas",
    tags=["ideas"],
    status_code=status.HTTP_201_CREATED,
    response_model=Idea,
)
async def create_idea(
    body: IdeaCreate,
    access: MemberContent,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    response: Response,
) -> Idea:
    idea, replay = await ideas.create(db, access, idempotency_key, body)
    await db.commit()
    if replay:
        response.status_code = status.HTTP_200_OK
    return idea


@router.get("/ideas/{idea_id}", tags=["ideas"], response_model=Idea)
async def get_idea(idea_id: UUID, access: MemberContent, db: DbSession) -> Idea:
    return await ideas.view(db, access, await ideas.get(db, access, idea_id))


@router.patch("/ideas/{idea_id}", tags=["ideas"], response_model=Idea)
async def update_idea(idea_id: UUID, body: IdeaPatch, access: MemberContent, db: DbSession) -> Idea:
    idea = await ideas.update(db, access, idea_id, body)
    await db.commit()
    return idea


@router.delete("/ideas/{idea_id}", tags=["ideas"], status_code=status.HTTP_204_NO_CONTENT)
async def archive_idea(idea_id: UUID, access: MemberContent, db: DbSession) -> None:
    await ideas.archive(db, access, idea_id)
    await db.commit()


@router.get("/trips", tags=["trips"], response_model=Page[Trip])
async def list_trips(
    access: MemberContent,
    db: DbSession,
    cursor: Cursor = None,
    limit: Limit = 50,
    q: Annotated[str | None, Query(max_length=160)] = None,
) -> Page[Trip]:
    rows = await trips.page(db, access, decode_cursor(cursor), limit, q)
    page = rows[:limit]
    return Page(
        items=await trips.views(db, access, page),
        next_cursor=encode_cursor(page[-1].id) if len(rows) > limit and page else None,
    )


@router.post(
    "/trips",
    tags=["trips"],
    status_code=status.HTTP_201_CREATED,
    response_model=Trip,
)
async def create_trip(
    body: TripCreate,
    access: MemberContent,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    response: Response,
) -> Trip:
    trip, replay = await trips.create(db, access, idempotency_key, body)
    await db.commit()
    if replay:
        response.status_code = status.HTTP_200_OK
    return trip


@router.get("/trips/{trip_id}", tags=["trips"], response_model=Trip)
async def get_trip(trip_id: UUID, access: MemberContent, db: DbSession) -> Trip:
    return await trips.view(db, access, await trips.get(db, access, trip_id))


@router.patch("/trips/{trip_id}", tags=["trips"], response_model=Trip)
async def update_trip(trip_id: UUID, body: TripPatch, access: MemberContent, db: DbSession) -> Trip:
    trip = await trips.update(db, access, trip_id, body)
    await db.commit()
    return trip


@router.patch(
    "/trips/{trip_id}/preparation/{item_id}",
    tags=["trips"],
    response_model=PreparationItem,
)
async def update_trip_preparation_item(
    trip_id: UUID,
    item_id: UUID,
    body: PreparationItemPatch,
    access: MemberContent,
    db: DbSession,
) -> PreparationItem:
    item = await trips.update_preparation_item(db, access, trip_id, item_id, body)
    await db.commit()
    return item


@router.delete("/trips/{trip_id}", tags=["trips"], status_code=status.HTTP_204_NO_CONTENT)
async def archive_trip(trip_id: UUID, access: MemberContent, db: DbSession) -> None:
    await trips.archive(db, access, trip_id)
    await db.commit()


@router.get("/trips/{trip_id}/history", tags=["trips"], response_model=list[TripDateChange])
async def trip_date_history(
    trip_id: UUID, access: MemberContent, db: DbSession
) -> list[TripDateChange]:
    return await trips.history(db, access, trip_id)


@router.get("/tasks", tags=["tasks"], response_model=Page[Task])
async def list_tasks(
    access: MemberContent, db: DbSession, cursor: Cursor = None, limit: Limit = 50
) -> Page[Task]:
    rows = await tasks.page(db, access, decode_cursor(cursor), limit)
    page = rows[:limit]
    return Page(
        items=await tasks.views(db, access, page),
        next_cursor=encode_cursor(page[-1].id) if len(rows) > limit and page else None,
    )


@router.post(
    "/tasks",
    tags=["tasks"],
    status_code=status.HTTP_201_CREATED,
    response_model=Task,
)
async def create_task(
    body: TaskCreate,
    access: MemberContent,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    response: Response,
) -> Task:
    task, replay = await tasks.create(db, access, idempotency_key, body)
    await db.commit()
    if replay:
        response.status_code = status.HTTP_200_OK
    return task


@router.get("/tasks/{task_id}", tags=["tasks"], response_model=Task)
async def get_task(task_id: UUID, access: MemberContent, db: DbSession) -> Task:
    return await tasks.view(db, access, await tasks.get(db, access, task_id))


@router.patch("/tasks/{task_id}", tags=["tasks"], response_model=Task)
async def update_task(task_id: UUID, body: TaskPatch, access: MemberContent, db: DbSession) -> Task:
    task = await tasks.update(db, access, task_id, body)
    await db.commit()
    return task


@router.delete("/tasks/{task_id}", tags=["tasks"], status_code=status.HTTP_204_NO_CONTENT)
async def cancel_task(task_id: UUID, access: MemberContent, db: DbSession) -> None:
    await tasks.cancel(db, access, task_id)
    await db.commit()


@router.get("/shopping", tags=["shopping"], response_model=ShoppingList)
async def get_shopping_list(
    access: MemberContent, db: DbSession, cursor: Cursor = None, limit: Limit = 50
) -> ShoppingList:
    items, next_id = await shopping.page_items(db, access, decode_cursor(cursor), limit)
    return items.model_copy(
        update={"next_cursor": encode_cursor(next_id) if next_id is not None else None}
    )


@router.post(
    "/shopping/items",
    tags=["shopping"],
    status_code=status.HTTP_201_CREATED,
    response_model=ShoppingItem,
    responses={200: {"model": ShoppingItem, "description": "Existing active item."}},
)
async def add_shopping_item(
    body: ShoppingItemCreate,
    access: MemberContent,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    response: Response,
) -> ShoppingItem:
    item, replay = await shopping.add(db, access, idempotency_key, body)
    await db.commit()
    if replay:
        response.status_code = status.HTTP_200_OK
    return item


@router.patch("/shopping/items/{item_id}", tags=["shopping"], response_model=ShoppingItem)
async def update_shopping_item(
    item_id: UUID, body: ShoppingItemPatch, access: MemberContent, db: DbSession
) -> ShoppingItem:
    item = await shopping.update(db, access, item_id, body)
    await db.commit()
    return item


@router.post("/shopping/items/{item_id}/purchase", tags=["shopping"], response_model=ShoppingItem)
async def purchase_shopping_item(
    item_id: UUID, access: MemberContent, db: DbSession
) -> ShoppingItem:
    item = await shopping.purchase(db, access, item_id)
    await db.commit()
    return item


@router.post("/shopping/items/{item_id}/undo", tags=["shopping"], response_model=ShoppingItem)
async def undo_shopping_item(item_id: UUID, access: MemberContent, db: DbSession) -> ShoppingItem:
    item = await shopping.undo(db, access, item_id)
    await db.commit()
    return item


@router.delete(
    "/shopping/items/{item_id}", tags=["shopping"], status_code=status.HTTP_204_NO_CONTENT
)
async def remove_shopping_item(item_id: UUID, access: MemberContent, db: DbSession) -> None:
    await shopping.remove(db, access, item_id)
    await db.commit()


# --- Knowledge search ------------------------------------------------------------------------


@router.get("/search", tags=["search"], response_model=Page[SearchHit])
async def search(
    request: Annotated[SearchRequest, Query()],
    access: MemberContent,
    db: DbSession,
    settings: AppSettings,
) -> Page[SearchHit]:
    if not settings.embeddings_enabled:
        return await knowledge_search.search_captures(db, access, request)
    key = settings.openai_api_key
    model = settings.openai_embedding_model
    assert key and model
    async with httpx.AsyncClient(
        base_url="https://api.openai.com/v1/",
        timeout=35,
        trust_env=False,
    ) as client:
        provider = OpenAIEmbedding(client, key.get_secret_value(), model)
        return await knowledge_search.search_captures(db, access, request, provider, model)


@router.get(
    "/knowledge/relationships",
    tags=["search"],
    response_model=Page[RelationshipSuggestion],
)
async def list_relationship_suggestions(
    access: MemberContent,
    db: DbSession,
    status_filter: Annotated[
        Literal["pending", "accepted", "rejected", "expired"] | None,
        Query(alias="status"),
    ] = "pending",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Cursor = None,
) -> Page[RelationshipSuggestion]:
    items = await knowledge_relationships.list_suggestions(
        db, access, status=status_filter, limit=limit + 1, cursor=decode_cursor(cursor)
    )
    has_more = len(items) > limit
    items = items[:limit]
    return Page(
        items=items,
        next_cursor=encode_cursor(items[-1].id) if has_more and items else None,
    )


@router.post(
    "/knowledge/relationships/{relationship_id}/resolve",
    tags=["search"],
    response_model=RelationshipSuggestion,
)
async def resolve_relationship_suggestion(
    relationship_id: UUID,
    body: RelationshipResolveRequest,
    access: MemberContent,
    db: DbSession,
) -> RelationshipSuggestion:
    suggestion = await knowledge_relationships.resolve(db, access, relationship_id, body.decision)
    await db.commit()
    return suggestion


@router.post(
    "/knowledge/relationships/{relationship_id}/undo",
    tags=["search"],
    response_model=RelationshipSuggestion,
)
async def undo_relationship_suggestion(
    relationship_id: UUID,
    access: MemberContent,
    db: DbSession,
) -> RelationshipSuggestion:
    suggestion = await knowledge_relationships.undo(db, access, relationship_id)
    await db.commit()
    return suggestion


# --- Enrollment and device sessions ---------------------------------------------------------


def _device_session(issued: sessions.IssuedSession) -> DeviceSession:
    return DeviceSession(
        token_type="Bearer",  # noqa: S106
        access_token=issued.access_token,
        access_expires_at=issued.access_expires_at,
        refresh_token=issued.refresh_token,
        refresh_expires_at=issued.refresh_expires_at,
        me=_me(issued.user, issued.family, issued.device),
    )


def _me(user: models.User, family: models.Family, device: models.Device) -> Me:
    return Me(
        user=UserSummary(id=user.id, display_name=user.display_name),
        family=FamilySummary(id=family.id, name=family.name, timezone=family.timezone),
        device=DeviceSummary(id=device.id, name=device.name),
    )


@router.post(
    "/auth/enrollment-requests",
    tags=["enrollment"],
    status_code=status.HTTP_201_CREATED,
    response_model=EnrollmentChallenge,
)
async def create_enrollment_request(
    body: EnrollmentCreateRequest,
    idempotency_key: IdempotencyKey,
    request: Request,
    db: DbSession,
    settings: AppSettings,
) -> EnrollmentChallenge:
    rate_limit(request, "enroll-create", client_ip(request), limit=10, window_seconds=600)
    challenge = await enrollment.create_request(
        db,
        settings,
        display_name=body.display_name,
        device=enrollment.DeviceDetails(
            name=body.device.name,
            platform=body.device.platform,
            os_version=body.device.os_version,
            app_version=body.device.app_version,
        ),
        idempotency_key=idempotency_key,
    )
    return EnrollmentChallenge(
        request_id=challenge.request_id,
        code=challenge.code,
        polling_token=challenge.polling_token,
        expires_at=challenge.expires_at,
        poll_interval_seconds=settings.enrollment_poll_interval_seconds,
    )


@router.get(
    "/auth/enrollment-requests/{request_id}/status",
    tags=["enrollment"],
    response_model=EnrollmentStatusResponse,
)
async def get_enrollment_status(
    request_id: UUID, token: PollToken, request: Request, db: DbSession, settings: AppSettings
) -> EnrollmentStatusResponse:
    rate_limit(request, "enroll-poll", str(request_id), limit=60, window_seconds=60)
    rate_limit(request, "enroll-poll-ip", client_ip(request), limit=240, window_seconds=60)
    result = await enrollment.poll(db, settings, request_id, token)
    pending = result.status == "pending"
    return EnrollmentStatusResponse(
        status=result.status,
        expires_at=result.expires_at,
        poll_interval_seconds=settings.enrollment_poll_interval_seconds if pending else None,
        session=_device_session(result.session) if result.session else None,
    )


@router.post(
    "/auth/enrollment-requests/{request_id}/cancel",
    tags=["enrollment"],
    status_code=status.HTTP_204_NO_CONTENT,
)
async def cancel_enrollment_request(
    request_id: UUID, token: PollToken, request: Request, db: DbSession, settings: AppSettings
) -> None:
    rate_limit(request, "enroll-poll", str(request_id), limit=60, window_seconds=60)
    await enrollment.cancel(db, settings, request_id, token)


@router.post("/auth/session/refresh", tags=["session"], response_model=DeviceSession)
async def refresh_session(
    body: RefreshRequest, request: Request, db: DbSession, settings: AppSettings
) -> DeviceSession:
    rate_limit(request, "refresh", client_ip(request), limit=30, window_seconds=60)
    return _device_session(await sessions.refresh(db, settings, body.refresh_token))


@router.post("/auth/logout", tags=["session"], status_code=status.HTTP_204_NO_CONTENT)
async def logout(member: Member, db: DbSession) -> None:
    await sessions.logout(db, member)


@router.get("/auth/me", tags=["session"], response_model=Me)
async def get_me(member: Member) -> Me:
    return _me(member.user, member.family, member.device)


# --- Family ----------------------------------------------------------------------------------


@router.post(
    "/privacy/requests",
    tags=["privacy"],
    status_code=status.HTTP_202_ACCEPTED,
    response_model=PrivacyRequestView,
)
async def create_privacy_request(
    body: PrivacyRequestCreate,
    member: Member,
    db: DbSession,
    settings: AppSettings,
    request: Request,
    idempotency_key: IdempotencyKey,
) -> PrivacyRequestView:
    rate_limit(request, "privacy-request", str(member.user.id), limit=5, window_seconds=3600)
    result, _ = await privacy_service.create(db, settings, member.user, idempotency_key, body)
    return result


@router.get(
    "/privacy/requests/{request_id}",
    tags=["privacy"],
    response_model=PrivacyRequestView,
)
async def get_privacy_request(
    request_id: UUID, member: Member, db: DbSession
) -> PrivacyRequestView:
    return await privacy_service.view_request(db, member.user, request_id)


@router.get("/privacy/usage", tags=["privacy"], response_model=PrivacyUsage)
async def get_privacy_usage(member: Member, db: DbSession, settings: AppSettings) -> PrivacyUsage:
    return await privacy_service.usage(db, settings, member.user)


@router.get(
    "/privacy/requests/{request_id}/download",
    tags=["privacy"],
    response_class=FileResponse,
)
async def download_privacy_export(
    request_id: UUID,
    member: Member,
    db: DbSession,
    settings: AppSettings,
) -> FileResponse:
    row = await privacy_service.get_request(db, member.user, request_id)
    if row.operation != "export" or row.status != "completed":
        raise ApiError(409, ErrorCode.CONFLICT, "Privacy export is not ready")
    path = settings.attachment_dir / "privacy-exports" / f"{row.id}.zip"
    if not path.is_file():
        raise ApiError(404, ErrorCode.NOT_FOUND, "Privacy export is unavailable")
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"miveralta-export-{row.id}.zip",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/privacy/requests/{request_id}/confirm",
    tags=["privacy"],
    status_code=status.HTTP_202_ACCEPTED,
    response_model=PrivacyRequestView,
)
async def confirm_privacy_deletion(
    request_id: UUID,
    body: PrivacyRequestConfirm,
    member: Member,
    db: DbSession,
    settings: AppSettings,
    request: Request,
) -> PrivacyRequestView:
    rate_limit(request, "privacy-confirm", str(member.user.id), limit=5, window_seconds=3600)
    return await privacy_service.confirm_delete(
        db, settings, member.user, request_id, body.action_digest
    )


@router.get("/families/current", tags=["family"], response_model=FamilySummary)
async def get_family(member: Member) -> FamilySummary:
    family = member.family
    return FamilySummary(id=family.id, name=family.name, timezone=family.timezone)


@router.get("/families/current/members", tags=["family"], response_model=list[FamilyMember])
async def list_family_members(member: Member, db: DbSession) -> list[FamilyMember]:
    users = await db.execute(
        select(models.User)
        .where(
            models.User.family_id == member.family.id,
            models.User.role == models.ROLE_MEMBER,
            models.User.status == "active",
        )
        .order_by(models.User.display_name, models.User.id)
    )
    return [FamilyMember(id=u.id, display_name=u.display_name) for u in users.scalars()]


@router.get("/families/current/settings", tags=["family"], response_model=FamilySettings)
async def get_family_settings(member: Member) -> FamilySettings:
    family = member.family
    return FamilySettings(
        timezone=family.timezone,
        default_visibility=family.default_visibility,
        quiet_hours=None,
    )


# --- Attachments and captures ----------------------------------------------------------------


@router.post(
    "/attachments",
    tags=["captures"],
    status_code=status.HTTP_201_CREATED,
    response_model=Attachment,
)
async def upload_attachment(
    access: MemberContent,
    member: Member,
    db: DbSession,
    settings: AppSettings,
    request: Request,
    idempotency_key: IdempotencyKey,
    kind: Annotated[AttachmentKind, Form()],
    file: Annotated[UploadFile, File()],
) -> Attachment:
    rate_limit(request, "attachment-upload", str(member.user.id), limit=60, window_seconds=3600)
    row = await attachments.upload(
        db,
        access,
        settings.attachment_dir,
        settings.attachment_max_bytes,
        settings.attachment_user_budget_bytes,
        settings.attachment_family_budget_bytes,
        idempotency_key,
        kind,
        file,
    )
    return attachments.attachment_view(row)


@router.get(
    "/attachments/{attachment_id}/content",
    tags=["captures"],
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def get_attachment_content(
    attachment_id: UUID, access: MemberContent, db: DbSession, settings: AppSettings
) -> Response:
    row = await captures.attachment_for_read(db, access, attachment_id)
    path = attachments.attachment_path(settings.attachment_dir, row.id)
    if not await run_in_threadpool(path.is_file):
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=str(row.id),
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/captures", tags=["captures"], response_model=Page[Capture])
async def list_captures(
    access: MemberContent,
    db: DbSession,
    cursor: Cursor = None,
    limit: Limit = 50,
    capture_status: Annotated[CaptureStatus | None, Query(alias="status")] = None,
) -> Page[Capture]:
    rows = await captures.page(db, access, decode_cursor(cursor), limit, capture_status)
    page = rows[:limit]
    return Page(
        items=await captures.views(db, access, page),
        next_cursor=encode_cursor(page[-1].id) if len(rows) > limit else None,
    )


@router.post(
    "/captures",
    tags=["captures"],
    status_code=status.HTTP_202_ACCEPTED,
    response_model=Capture,
    responses={200: {"model": Capture, "description": "Replay of an earlier Idempotency-Key."}},
)
async def create_capture(
    body: CaptureCreate,
    access: MemberContent,
    settings: AppSettings,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    response: Response,
) -> Capture:
    capture, replay = await captures.create(db, access, idempotency_key, body)
    if (
        not replay
        and settings.embeddings_enabled
        and (capture.original.text or capture.original.url)
        and settings.openai_embedding_model is not None
    ):
        await knowledge_embeddings.enqueue_capture_index(
            db,
            capture.id,
            access.family_id,
            access.member_id,
            capture.updated_at,
            settings.openai_embedding_model,
        )
    await db.commit()
    if replay:
        response.status_code = status.HTTP_200_OK
    return capture


@router.get("/captures/{capture_id}", tags=["captures"], response_model=Capture)
async def get_capture(capture_id: UUID, access: MemberContent, db: DbSession) -> Capture:
    return await captures.view(db, access, await captures.get(db, access, capture_id))


@router.patch("/captures/{capture_id}", tags=["captures"], response_model=Capture)
async def update_capture(
    capture_id: UUID, body: CapturePatch, access: MemberContent, db: DbSession
) -> Capture:
    current = await captures.get(db, access, capture_id, owner_only=True)
    if current.visibility != body.visibility:
        await knowledge_embeddings.invalidate_capture(db, capture_id)
    capture = await captures.set_visibility(db, access, capture_id, body.visibility)
    await db.commit()
    return capture


@router.post("/captures/{capture_id}/retry", tags=["captures"], response_model=Capture)
async def retry_capture(
    capture_id: UUID, access: MemberContent, idempotency_key: IdempotencyKey, db: DbSession
) -> Capture:
    capture = await captures.reprocess(db, access, capture_id, idempotency_key)
    await db.commit()
    return capture


# --- Conversation, interactions and actions --------------------------------------------------


@router.get("/conversations/current", tags=["conversation"], response_model=Conversation)
async def get_current_conversation(access: MemberContent, db: DbSession) -> Conversation:
    result = await conversation.view(db, await captures.current_conversation(db, access))
    await db.commit()
    return result


@router.get(
    "/conversations/{conversation_id}/messages",
    tags=["conversation"],
    response_model=Page[Message],
)
async def list_messages(
    conversation_id: UUID,
    access: MemberContent,
    db: DbSession,
    cursor: Annotated[str | None, Query(description="Older page (newest first).")] = None,
    after_seq: Annotated[
        int | None, Query(ge=0, description="Catch up: messages with seq > after_seq, ascending.")
    ] = None,
    limit: Limit = 50,
) -> Page[Message]:
    items = await conversation.messages(
        db, access, conversation_id, decode_cursor(cursor), after_seq, limit
    )
    return Page(
        items=items[:limit],
        next_cursor=encode_cursor(items[limit - 1].id)
        if after_seq is None and len(items) > limit
        else None,
    )


@router.get("/interactions", tags=["conversation"], response_model=Page[Interaction])
async def list_interactions(
    access: MemberContent,
    db: DbSession,
    interaction_status: Annotated[InteractionStatus | None, Query(alias="status")] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> Page[Interaction]:
    items = await conversation.interactions(
        db, access, interaction_status, decode_cursor(cursor), limit
    )
    return Page(
        items=items[:limit],
        next_cursor=encode_cursor(items[limit - 1].id) if len(items) > limit else None,
    )


@router.get("/interactions/{interaction_id}", tags=["conversation"], response_model=Interaction)
async def get_interaction(
    interaction_id: UUID, access: MemberContent, db: DbSession
) -> Interaction:
    return conversation.interaction_view(
        await conversation.get_interaction(db, access, interaction_id), utcnow()
    )


@router.get("/recipe-drafts", tags=["recipes"], response_model=Page[RecipeDraftView])
async def list_recipe_drafts(
    access: MemberContent,
    db: DbSession,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> Page[RecipeDraftView]:
    return await recipe_service.list_drafts(db, access, decode_cursor(cursor), limit)


@router.get("/recipe-drafts/{draft_id}", tags=["recipes"], response_model=RecipeDraftView)
async def get_recipe_draft(draft_id: UUID, access: MemberContent, db: DbSession) -> RecipeDraftView:
    return await recipe_service.get_draft(db, access, draft_id)


@router.patch("/recipe-drafts/{draft_id}", tags=["recipes"], response_model=RecipeDraftView)
async def update_recipe_draft(
    draft_id: UUID,
    body: KitchenRecipeCreate,
    access: MemberContent,
    db: DbSession,
) -> RecipeDraftView:
    result = await recipe_service.update_draft(db, access, draft_id, body)
    await db.commit()
    return result


@router.post("/recipe-drafts/{draft_id}/confirm", tags=["recipes"], response_model=Interaction)
async def confirm_recipe_draft(draft_id: UUID, access: MemberContent, db: DbSession) -> Interaction:
    (
        payload,
        key,
        source_capture_id,
        partner_recipe_id,
        partner_version,
    ) = await recipe_service.confirmation_data(db, access, draft_id)
    if source_capture_id is None:
        raise ApiError(409, ErrorCode.CONFLICT, "Recipe draft has no conversation source")
    capture = await db.scalar(
        select(CaptureRow).where(
            CaptureRow.id == source_capture_id,
            access.owned(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
        )
    )
    if capture is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    locale = "ru" if re_search(r"[А-Яа-яЁё]", capture.text or "") else "en"
    action = actions.RecipeConfirmation(
        intent="recipe.edit" if partner_recipe_id is not None else "recipe.save",
        family=access.family_id,
        owner=access.member_id,
        draft_id=draft_id,
        idempotency_key=key,
        recipe=payload,
        locale=locale,
        partner_recipe_id=partner_recipe_id,
        partner_version=partner_version,
    )
    now = utcnow()
    message = await conversation.append(db, capture, "assistant", action.summary)
    interaction = await actions.stage_recipe(
        db, access, message, action, now, now + conversation.INTERACTION_TTL
    )
    await db.commit()
    return conversation.interaction_view(interaction, now)


@router.post(
    "/recipe-drafts/{draft_id}/refresh",
    tags=["recipes"],
    response_model=RecipeRefreshView,
)
async def refresh_recipe_draft(
    draft_id: UUID,
    access: MemberContent,
    db: DbSession,
    request: Request,
    settings: AppSettings,
) -> RecipeRefreshView:
    async with _kitchen_client(request, settings) as client:
        try:
            draft, current_recipe = await recipe_service.refresh_saved_draft(
                db, access, draft_id, client=client
            )
        except KitchenClientError:
            raise ApiError(503, ErrorCode.UNAVAILABLE, "Family Kitchen is unavailable") from None
    await db.commit()
    return RecipeRefreshView(draft=draft, current_recipe=current_recipe)


@router.post("/recipe-drafts/{draft_id}/retry", tags=["recipes"], response_model=RecipeDraftView)
async def retry_recipe_draft(
    draft_id: UUID,
    access: MemberContent,
    db: DbSession,
    request: Request,
    settings: AppSettings,
) -> RecipeDraftView:
    async with _kitchen_client(request, settings) as client:
        result = await recipe_service.retry_draft(db, access, draft_id, client=client)
    await db.commit()
    return result


@router.get("/recipes/search", tags=["recipes"], response_model=Page[KitchenRecipeRef])
async def search_kitchen_recipes(
    q: Annotated[str, Query(min_length=1, max_length=200)],
    access: MemberContent,
    request: Request,
    settings: AppSettings,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
) -> Page[KitchenRecipeRef]:
    async with _kitchen_client(request, settings) as client:
        if client is None:
            raise ApiError(503, ErrorCode.UNAVAILABLE, "Family Kitchen is unavailable")
        try:
            return await recipe_service.search_recipes(client, access, q, cursor)
        except KitchenClientError:
            raise ApiError(503, ErrorCode.UNAVAILABLE, "Family Kitchen is unavailable") from None


@router.post(
    "/interactions/{interaction_id}/resolve", tags=["conversation"], response_model=Interaction
)
async def resolve_interaction(
    interaction_id: UUID,
    body: ResolveRequest,
    access: MemberContent,
    idempotency_key: IdempotencyKey,
    db: DbSession,
    request: Request,
    settings: AppSettings,
) -> Interaction:
    async def submit(thread_id: UUID, answer: str, now: datetime) -> UUID:
        capture, _ = await captures.create(
            db,
            access,
            uuid5(interaction_id, str(idempotency_key)),
            CaptureCreate(
                source="chat_text",
                text=answer,
                conversation_id=thread_id,
                client_created_at=now,
            ),
        )
        return capture.id

    try:
        async with _kitchen_client(request, settings) as client:
            result = await conversation.resolve(
                db,
                access,
                interaction_id,
                idempotency_key,
                body,
                submit,
                kitchen_client=client,
            )
    except actions.StaleAction:
        await db.commit()
        raise
    await db.commit()
    return result


@router.get("/actions", tags=["actions"], response_model=Page[ActionRecord])
async def list_actions(
    access: MemberContent,
    db: DbSession,
    action_status: Annotated[ActionStatus | None, Query(alias="status")] = None,
    cursor: Cursor = None,
    limit: Limit = 50,
) -> Page[ActionRecord]:
    items = await actions.list_actions(
        db, access, action_status, decode_cursor(cursor), limit, utcnow()
    )
    return Page(
        items=items[:limit],
        next_cursor=encode_cursor(items[limit - 1].id) if len(items) > limit else None,
    )


@router.get("/integrations", tags=["integrations"], response_model=list[IntegrationStatus])
async def list_integrations(
    principal: Member, db: DbSession, settings: AppSettings
) -> list[IntegrationStatus]:
    google = await google_service.integration_status(db, settings, principal)
    sole_connection = google.connections[0] if len(google.connections) == 1 else None
    return [
        IntegrationStatus(
            provider="google",
            scope="user",
            status=google.status,
            account_label=sole_connection.email if sole_connection else None,
            connected_at=sole_connection.connected_at if sole_connection else None,
        ),
        IntegrationStatus(
            provider="movies",
            scope="family",
            status=(
                "connected"
                if settings.tmdb_api_key and settings.movies_base_url and settings.movies_token
                else "not_configured"
            ),
        ),
        IntegrationStatus(
            provider="kitchen",
            scope="family",
            status=(
                "connected"
                if settings.family_kitchen_base_url and settings.family_kitchen_token
                else "not_configured"
            ),
        ),
    ]
