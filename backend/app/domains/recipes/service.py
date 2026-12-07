import json
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.schemas.common import Page
from app.api.v1.schemas.recipes import RecipeDraftView
from app.core.errors import ApiError, ErrorCode
from app.core.ids import uuid7
from app.domains.capture.models import CaptureRow
from app.domains.identity.content_access import ContentAccess
from app.domains.recipes.client import KitchenClient, KitchenClientError
from app.domains.recipes.contracts import (
    KitchenRecipeCreate,
    KitchenRecipeDetails,
    KitchenRecipeRef,
)
from app.domains.recipes.models import RecipeDraftRow


def _view(row: RecipeDraftRow) -> RecipeDraftView:
    payload = row.confirmed_payload or row.normalized_draft["payload"]
    missing = []
    if not payload.get("title"):
        missing.append("title")
    if not payload.get("ingredients"):
        missing.append("ingredients")
    if not payload.get("instructions"):
        missing.append("instructions")
    return RecipeDraftView(
        id=row.id,
        recipe=KitchenRecipeCreate.model_validate(payload),
        title=str(payload.get("title") or ""),
        source_url=row.source_url,
        visibility="private",
        status=row.status,
        missing_fields=missing,
        partner_recipe_id=row.partner_recipe_id,
        partner_version=row.partner_version,
        partner_canonical_url=row.partner_canonical_url,
        failure_code=row.failure_code,
    )


async def create_draft(
    db: AsyncSession,
    access: ContentAccess,
    payload: KitchenRecipeCreate,
    *,
    source_capture_id: UUID | None,
    source_url: str | None,
    idempotency_key: UUID | None = None,
) -> RecipeDraftRow:
    if source_capture_id is not None:
        capture = await db.scalar(
            select(CaptureRow).where(
                CaptureRow.id == source_capture_id,
                access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
            )
        )
        if capture is None:
            raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    draft_payload = payload.model_dump(mode="json")
    draft_payload["visibility"] = "private"
    resolved_source_url = source_url or (str(payload.source_url) if payload.source_url else None)
    if idempotency_key is not None:
        existing = await db.scalar(
            select(RecipeDraftRow).where(RecipeDraftRow.idempotency_key == idempotency_key)
        )
        if existing is not None:
            if (
                existing.family_id != access.family_id
                or existing.owner_id != access.member_id
                or existing.source_capture_id != source_capture_id
                or existing.source_url != resolved_source_url
                or existing.normalized_draft.get("payload") != draft_payload
            ):
                raise ApiError(
                    409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used"
                )
            return existing
    row = RecipeDraftRow(
        family_id=access.family_id,
        owner_id=access.member_id,
        source_capture_id=source_capture_id,
        source_url=resolved_source_url,
        normalized_draft={"payload": draft_payload},
        visibility="private",
        status="draft",
        idempotency_key=idempotency_key or uuid7(),
    )
    db.add(row)
    await db.flush()
    return row


async def get_draft(db: AsyncSession, access: ContentAccess, draft_id: UUID) -> RecipeDraftView:
    row = await db.scalar(
        select(RecipeDraftRow).where(
            RecipeDraftRow.id == draft_id,
            RecipeDraftRow.family_id == access.family_id,
            RecipeDraftRow.owner_id == access.member_id,
        )
    )
    if row is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    return _view(row)


async def update_draft(
    db: AsyncSession,
    access: ContentAccess,
    draft_id: UUID,
    payload: KitchenRecipeCreate,
) -> RecipeDraftView:
    row = await _owned_row(db, access, draft_id, lock=True)
    if row.status == "not_saved" and row.failure_code == "version_conflict":
        raise ApiError(409, ErrorCode.CONFLICT, "Refresh the Kitchen recipe before editing")
    is_saved_edit = row.status in {"saved", "not_saved"} and (
        row.partner_recipe_id is not None and row.partner_version is not None
    )
    if not is_saved_edit and (row.status != "draft" or row.confirmed_payload is not None):
        raise ApiError(409, ErrorCode.CONFLICT, "Confirmed recipe drafts cannot be edited")
    recipe = payload
    if recipe.source_url is None and row.source_url is not None:
        recipe = KitchenRecipeCreate.model_validate(
            {**recipe.model_dump(mode="json"), "source_url": row.source_url}
        )
    row.source_url = str(recipe.source_url) if recipe.source_url else row.source_url
    normalized = recipe.model_dump(mode="json")
    normalized["visibility"] = recipe.visibility
    row.normalized_draft = {"payload": normalized}
    if is_saved_edit:
        row.status = "draft"
        row.confirmed_payload = None
        row.idempotency_key = uuid7()
        row.failure_code = None
    await db.flush()
    return _view(row)


async def confirmation_data(
    db: AsyncSession, access: ContentAccess, draft_id: UUID
) -> tuple[KitchenRecipeCreate, UUID, UUID | None, int | None, int | None]:
    row = await _owned_row(db, access, draft_id, lock=True)
    payload = KitchenRecipeCreate.model_validate(row.normalized_draft["payload"])
    if not payload.title.strip() or not payload.ingredients or not payload.instructions:
        raise ApiError(409, ErrorCode.CONFLICT, "Recipe draft is incomplete")
    if row.status != "draft" or row.confirmed_payload is not None:
        raise ApiError(409, ErrorCode.CONFLICT, "Recipe draft is not awaiting confirmation")
    if (row.partner_recipe_id is None) != (row.partner_version is None):
        raise ApiError(409, ErrorCode.CONFLICT, "Kitchen recipe reference is incomplete")
    return (
        payload,
        row.idempotency_key,
        row.source_capture_id,
        row.partner_recipe_id,
        row.partner_version,
    )


async def list_drafts(
    db: AsyncSession, access: ContentAccess, cursor: UUID | None, limit: int
) -> Page[RecipeDraftView]:
    query = select(RecipeDraftRow).where(
        RecipeDraftRow.family_id == access.family_id,
        RecipeDraftRow.owner_id == access.member_id,
    )
    if cursor is not None:
        query = query.where(RecipeDraftRow.id < cursor)
    rows = list(await db.scalars(query.order_by(RecipeDraftRow.id.desc()).limit(limit + 1)))
    page = rows[:limit]
    return Page(
        items=[_view(row) for row in page],
        next_cursor=str(page[-1].id) if len(rows) > limit and page else None,
    )


async def _owned_row(
    db: AsyncSession, access: ContentAccess, draft_id: UUID, *, lock: bool = False
) -> RecipeDraftRow:
    query = select(RecipeDraftRow).where(
        RecipeDraftRow.id == draft_id,
        RecipeDraftRow.family_id == access.family_id,
        RecipeDraftRow.owner_id == access.member_id,
    )
    if lock:
        query = query.with_for_update()
    row = await db.scalar(query)
    if row is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
    return row


async def save_draft(
    db: AsyncSession,
    access: ContentAccess,
    draft_id: UUID,
    payload: KitchenRecipeCreate,
    *,
    client: KitchenClient | None,
) -> RecipeDraftView:
    row = await _owned_row(db, access, draft_id, lock=True)
    candidate = payload.model_dump(mode="json")
    if row.confirmed_payload is not None and row.confirmed_payload != candidate:
        raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Confirmed recipe changed")
    if row.status == "saved":
        return _view(row)
    if not payload.title.strip() or not payload.ingredients or not payload.instructions:
        row.failure_code = "incomplete_recipe"
        row.status = "draft"
        await db.flush()
        return _view(row)
    if row.confirmed_payload is None:
        row.confirmed_payload = candidate
    if client is None:
        row.status = "not_saved"
        row.failure_code = "kitchen_not_configured"
        await db.flush()
        return _view(row)
    try:
        result = await client.create_recipe(
            access.family_id, access.member_id, row.idempotency_key, payload
        )
    except KitchenClientError as exc:
        row.status = "not_saved"
        row.failure_code = exc.code
        await db.flush()
        return _view(row)
    row.partner_recipe_id = result.recipe_id
    row.partner_version = result.version
    row.partner_canonical_url = str(result.canonical_url)
    row.failure_code = None
    row.status = "saved"
    await db.flush()
    return _view(row)


async def edit_saved_draft(
    db: AsyncSession,
    access: ContentAccess,
    draft_id: UUID,
    payload: KitchenRecipeCreate,
    *,
    partner_recipe_id: int,
    partner_version: int,
    client: KitchenClient | None,
) -> RecipeDraftView:
    row = await _owned_row(db, access, draft_id, lock=True)
    candidate = payload.model_dump(mode="json")
    is_confirmed_retry = row.status == "not_saved" and row.confirmed_payload == candidate
    is_new_confirmation = row.status == "draft" and row.confirmed_payload is None
    if (
        not (is_confirmed_retry or is_new_confirmation)
        or row.partner_recipe_id != partner_recipe_id
        or row.partner_version != partner_version
        or row.normalized_draft.get("payload") != candidate
    ):
        raise ApiError(409, ErrorCode.CONFLICT, "Recipe edit no longer matches confirmation")
    row.confirmed_payload = candidate
    if client is None:
        row.status = "not_saved"
        row.failure_code = "kitchen_not_configured"
        await db.flush()
        return _view(row)
    try:
        result = await client.edit_recipe(
            access.family_id,
            access.member_id,
            partner_recipe_id,
            partner_version,
            payload,
        )
    except KitchenClientError as exc:
        row.status = "not_saved"
        row.failure_code = exc.code
        await db.flush()
        return _view(row)
    row.partner_recipe_id = result.recipe_id
    row.partner_version = result.version
    row.partner_canonical_url = str(result.canonical_url)
    row.failure_code = None
    row.status = "saved"
    await db.flush()
    return _view(row)


async def retry_draft(
    db: AsyncSession,
    access: ContentAccess,
    draft_id: UUID,
    *,
    client: KitchenClient | None,
) -> RecipeDraftView:
    row = await _owned_row(db, access, draft_id, lock=True)
    if row.failure_code == "version_conflict":
        raise ApiError(409, ErrorCode.CONFLICT, "Refresh the Kitchen recipe before retrying")
    if row.status != "not_saved" or row.confirmed_payload is None:
        raise ApiError(409, ErrorCode.CONFLICT, "Recipe draft is not retryable")
    payload = KitchenRecipeCreate.model_validate(row.confirmed_payload)
    if row.partner_recipe_id is not None and row.partner_version is not None:
        return await edit_saved_draft(
            db,
            access,
            draft_id,
            payload,
            partner_recipe_id=row.partner_recipe_id,
            partner_version=row.partner_version,
            client=client,
        )
    return await save_draft(db, access, draft_id, payload, client=client)


async def refresh_saved_draft(
    db: AsyncSession,
    access: ContentAccess,
    draft_id: UUID,
    *,
    client: KitchenClient | None,
) -> tuple[RecipeDraftView, KitchenRecipeDetails]:
    row = await _owned_row(db, access, draft_id, lock=True)
    if (
        row.status != "not_saved"
        or row.failure_code != "version_conflict"
        or row.confirmed_payload is None
        or row.partner_recipe_id is None
        or row.partner_version is None
        or row.normalized_draft.get("payload") != row.confirmed_payload
    ):
        raise ApiError(409, ErrorCode.CONFLICT, "Recipe draft has no stale edit to refresh")
    if client is None:
        raise KitchenClientError("kitchen_not_configured")
    details = await client.get_recipe(access.family_id, access.member_id, row.partner_recipe_id)
    if details.reference.recipe_id != row.partner_recipe_id:
        raise KitchenClientError("invalid_response")

    row.partner_version = details.reference.version
    row.partner_canonical_url = str(details.reference.canonical_url)
    row.status = "draft"
    row.confirmed_payload = None
    row.failure_code = None
    row.idempotency_key = uuid7()
    await db.flush()
    return _view(row), details


async def search_recipes(
    client: KitchenClient,
    access: ContentAccess,
    query: str,
    cursor: str | None,
) -> Page[KitchenRecipeRef]:
    return await client.search_recipes(access.family_id, access.member_id, query, cursor)


def payload_snapshot(payload: KitchenRecipeCreate) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(payload.model_dump_json()))
