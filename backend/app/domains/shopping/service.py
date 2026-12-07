import unicodedata
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.api.v1.schemas.common import RecordRef
from app.api.v1.schemas.shopping import (
    ShoppingItem,
    ShoppingItemCreate,
    ShoppingItemPatch,
    ShoppingList,
)
from app.core.clock import utcnow
from app.core.errors import ApiError, ErrorCode
from app.domains.capture.models import CaptureRow
from app.domains.identity.content_access import ContentAccess, record_or_404
from app.domains.identity.models import ROLE_MEMBER, Family, User
from app.domains.shopping.models import ShoppingIdempotencyRow, ShoppingItemRow

_UNIT_ALIASES = {
    "ea": "each",
    "item": "each",
    "items": "each",
    "pc": "each",
    "pcs": "each",
    "piece": "each",
    "pieces": "each",
    "liter": "l",
    "liters": "l",
    "litre": "l",
    "litres": "l",
    "milliliter": "ml",
    "milliliters": "ml",
    "millilitre": "ml",
    "millilitres": "ml",
    "gram": "g",
    "grams": "g",
    "kilogram": "kg",
    "kilograms": "kg",
    "ounce": "oz",
    "ounces": "oz",
    "pound": "lb",
    "pounds": "lb",
}


def _clean(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).split())


def _normalized_name(name: str) -> str:
    return _clean(name).casefold()


def _unit_key(unit: str | None) -> str:
    normalized = _clean(unit or "each").casefold()
    return _UNIT_ALIASES.get(normalized, normalized)


def _active_member(access: ContentAccess) -> ColumnElement[bool]:
    return (
        select(User.id)
        .where(
            User.id == access.member_id,
            User.family_id == access.family_id,
            User.role == ROLE_MEMBER,
            User.status == "active",
        )
        .exists()
    )


async def _lock_family(db: AsyncSession, access: ContentAccess) -> None:
    record_or_404(
        await db.scalar(select(Family.id).where(Family.id == access.family_id).with_for_update())
    )


async def _require_active_member(db: AsyncSession, access: ContentAccess) -> None:
    record_or_404(
        await db.scalar(
            select(User.id).where(
                User.id == access.member_id,
                User.family_id == access.family_id,
                User.role == ROLE_MEMBER,
                User.status == "active",
            )
        )
    )


async def _item_view(db: AsyncSession, access: ContentAccess, row: ShoppingItemRow) -> ShoppingItem:
    source_capture = None
    if row.source_capture_id is not None:
        capture = await db.scalar(
            select(CaptureRow).where(
                CaptureRow.id == row.source_capture_id,
                access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
            )
        )
        if capture is not None:
            source_capture = RecordRef(
                type="capture",
                id=capture.id,
                title=capture.text or capture.url or capture.source.replace("_", " ").title(),
            )
    return ShoppingItem(
        id=row.id,
        name=row.name,
        quantity=row.quantity,
        unit=row.unit,
        category=row.category,
        status=row.status,
        visibility="family",
        source_capture=source_capture,
        added_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def list_items(db: AsyncSession, access: ContentAccess) -> ShoppingList:
    await _require_active_member(db, access)
    rows = await db.scalars(
        select(ShoppingItemRow)
        .where(
            ShoppingItemRow.family_id == access.family_id,
            _active_member(access),
        )
        .order_by(ShoppingItemRow.id.desc())
    )
    return ShoppingList(
        id=access.family_id,
        name="Shopping list",
        items=[await _item_view(db, access, row) for row in rows],
        next_cursor=None,
    )


async def page_items(
    db: AsyncSession, access: ContentAccess, after: UUID | None, limit: int
) -> tuple[ShoppingList, UUID | None]:
    await _require_active_member(db, access)
    query = select(ShoppingItemRow).where(
        ShoppingItemRow.family_id == access.family_id,
        _active_member(access),
    )
    if after is not None:
        query = query.where(ShoppingItemRow.id < after)
    rows = list(await db.scalars(query.order_by(ShoppingItemRow.id.desc()).limit(limit + 1)))
    page = rows[:limit]
    return (
        ShoppingList(
            id=access.family_id,
            name="Shopping list",
            items=[await _item_view(db, access, row) for row in page],
            next_cursor=None,
        ),
        page[-1].id if len(rows) > limit and page else None,
    )


async def _get_item(
    db: AsyncSession, access: ContentAccess, item_id: UUID, *, lock: bool = False
) -> ShoppingItemRow:
    query = select(ShoppingItemRow).where(
        ShoppingItemRow.id == item_id,
        ShoppingItemRow.family_id == access.family_id,
        _active_member(access),
    )
    if lock:
        query = query.with_for_update(of=ShoppingItemRow)
    return record_or_404(await db.scalar(query))


async def _validate_source(
    db: AsyncSession, access: ContentAccess, source_capture_id: UUID | None
) -> None:
    if source_capture_id is None:
        return
    capture_id = await db.scalar(
        select(CaptureRow.id).where(
            CaptureRow.id == source_capture_id,
            access.visible(CaptureRow.family_id, CaptureRow.visibility, CaptureRow.owner_id),
        )
    )
    if capture_id is None:
        raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")


async def _by_idempotency(
    db: AsyncSession, access: ContentAccess, key: UUID
) -> ShoppingItemRow | None:
    return await db.scalar(
        select(ShoppingItemRow).where(
            ShoppingItemRow.family_id == access.family_id,
            ShoppingItemRow.created_by == access.member_id,
            ShoppingItemRow.idempotency_key == key,
        )
    )


async def _request_mapping(
    db: AsyncSession, access: ContentAccess, key: UUID
) -> ShoppingIdempotencyRow | None:
    return await db.scalar(
        select(ShoppingIdempotencyRow).where(
            ShoppingIdempotencyRow.family_id == access.family_id,
            ShoppingIdempotencyRow.member_id == access.member_id,
            ShoppingIdempotencyRow.idempotency_key == key,
        )
    )


async def _mapped_item(db: AsyncSession, access: ContentAccess, item_id: UUID) -> ShoppingItemRow:
    return record_or_404(
        await db.scalar(
            select(ShoppingItemRow).where(
                ShoppingItemRow.id == item_id,
                ShoppingItemRow.family_id == access.family_id,
                _active_member(access),
            )
        )
    )


async def _remember_request(
    db: AsyncSession,
    access: ContentAccess,
    key: UUID,
    digest: str,
    item: ShoppingItemRow,
) -> None:
    db.add(
        ShoppingIdempotencyRow(
            family_id=access.family_id,
            member_id=access.member_id,
            idempotency_key=key,
            request_hash=digest,
            item_id=item.id,
        )
    )
    await db.flush()


async def _active_named(
    db: AsyncSession, access: ContentAccess, normalized_name: str
) -> list[ShoppingItemRow]:
    return list(
        await db.scalars(
            select(ShoppingItemRow)
            .where(
                ShoppingItemRow.family_id == access.family_id,
                ShoppingItemRow.normalized_name == normalized_name,
                ShoppingItemRow.status == "active",
            )
            .order_by(ShoppingItemRow.created_at, ShoppingItemRow.id)
        )
    )


async def add(
    db: AsyncSession, access: ContentAccess, key: UUID, body: ShoppingItemCreate
) -> tuple[ShoppingItem, bool]:
    await _lock_family(db, access)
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
    mapping = await _request_mapping(db, access, key)
    if mapping is not None:
        if mapping.request_hash != digest:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        mapped_item = await _mapped_item(db, access, mapping.item_id)
        return await _item_view(db, access, mapped_item), True

    legacy_request = await _by_idempotency(db, access, key)
    if legacy_request is not None:
        if legacy_request.request_hash != digest:
            raise ApiError(409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used")
        await _remember_request(db, access, key, digest, legacy_request)
        return await _item_view(db, access, legacy_request), True

    await _validate_source(db, access, body.source_capture_id)
    name = _clean(body.name)
    normalized_name = _normalized_name(name)
    unit_key = _unit_key(body.unit)
    named_items = await _active_named(db, access, normalized_name)

    if body.unit_conflict_choice == "use_existing_unit":
        existing_item = await db.scalar(
            select(ShoppingItemRow).where(
                ShoppingItemRow.id == body.existing_item_id,
                ShoppingItemRow.family_id == access.family_id,
                ShoppingItemRow.normalized_name == normalized_name,
                ShoppingItemRow.status == "active",
            )
        )
        if existing_item is None:
            raise ApiError(404, ErrorCode.NOT_FOUND, "Not found")
        await _remember_request(db, access, key, digest, existing_item)
        return await _item_view(db, access, existing_item), True

    compatible_item = next((item for item in named_items if item.unit_key == unit_key), None)
    if compatible_item is not None:
        await _remember_request(db, access, key, digest, compatible_item)
        return await _item_view(db, access, compatible_item), True
    if named_items and body.unit_conflict_choice != "keep_separate":
        raise ApiError(
            409,
            ErrorCode.SHOPPING_UNIT_CONFLICT,
            "Choose whether to use the existing unit or keep this item separate",
        )

    row = ShoppingItemRow(
        family_id=access.family_id,
        created_by=access.member_id,
        name=name,
        normalized_name=normalized_name,
        quantity=body.quantity,
        unit=_clean(body.unit) if body.unit is not None else None,
        unit_key=unit_key,
        category=_clean(body.category) if body.category is not None else None,
        source_capture_id=body.source_capture_id,
        status="active",
        idempotency_key=key,
        request_hash=digest,
    )
    try:
        async with db.begin_nested():
            db.add(row)
            await db.flush()
    except IntegrityError as exc:
        mapping = await _request_mapping(db, access, key)
        if mapping is not None:
            if mapping.request_hash != digest:
                raise ApiError(
                    409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used"
                ) from exc
            mapped_item = await _mapped_item(db, access, mapping.item_id)
            return await _item_view(db, access, mapped_item), True
        legacy_request = await _by_idempotency(db, access, key)
        if legacy_request is not None:
            if legacy_request.request_hash != digest:
                raise ApiError(
                    409, ErrorCode.IDEMPOTENCY_KEY_REUSED, "Idempotency key already used"
                ) from exc
            await _remember_request(db, access, key, digest, legacy_request)
            return await _item_view(db, access, legacy_request), True
        compatible_item = next(
            (
                item
                for item in await _active_named(db, access, normalized_name)
                if item.unit_key == unit_key
            ),
            None,
        )
        if compatible_item is None:
            raise
        await _remember_request(db, access, key, digest, compatible_item)
        return await _item_view(db, access, compatible_item), True
    await _remember_request(db, access, key, digest, row)
    return await _item_view(db, access, row), False


async def update(
    db: AsyncSession, access: ContentAccess, item_id: UUID, body: ShoppingItemPatch
) -> ShoppingItem:
    row = await _get_item(db, access, item_id, lock=True)
    if row.status != "active":
        raise ApiError(409, ErrorCode.CONFLICT, "Only active items can be edited")

    name = _clean(body.name) if body.name is not None else row.name
    normalized_name = _normalized_name(name)
    unit = _clean(body.unit) if body.unit is not None else body.unit
    if "unit" not in body.model_fields_set:
        unit = row.unit
    unit_key = _unit_key(unit)
    other_items = await _active_named(db, access, normalized_name)
    if any(item.id != row.id and item.unit_key == unit_key for item in other_items):
        raise ApiError(409, ErrorCode.CONFLICT, "An active item with that name and unit exists")

    try:
        async with db.begin_nested():
            if "name" in body.model_fields_set and body.name is not None:
                row.name = name
                row.normalized_name = normalized_name
            if "quantity" in body.model_fields_set and body.quantity is not None:
                row.quantity = body.quantity
            if "unit" in body.model_fields_set:
                row.unit = unit
                row.unit_key = unit_key
            if "category" in body.model_fields_set:
                row.category = _clean(body.category) if body.category is not None else None
            row.updated_at = utcnow()
            await db.flush()
    except IntegrityError as exc:
        raise ApiError(
            409, ErrorCode.CONFLICT, "An active item with that name and unit exists"
        ) from exc
    return await _item_view(db, access, row)


async def purchase(db: AsyncSession, access: ContentAccess, item_id: UUID) -> ShoppingItem:
    row = await _get_item(db, access, item_id, lock=True)
    if row.status != "active":
        raise ApiError(409, ErrorCode.CONFLICT, "Only active items can be purchased")
    row.status = "purchased"
    row.purchased_at = row.updated_at = utcnow()
    await db.flush()
    return await _item_view(db, access, row)


async def undo(db: AsyncSession, access: ContentAccess, item_id: UUID) -> ShoppingItem:
    await _lock_family(db, access)
    row = await _get_item(db, access, item_id, lock=True)
    if row.status not in {"purchased", "removed"}:
        raise ApiError(409, ErrorCode.CONFLICT, "Only purchased or removed items can be restored")
    duplicates = await _active_named(db, access, row.normalized_name)
    if any(item.unit_key == row.unit_key for item in duplicates):
        raise ApiError(
            409,
            ErrorCode.SHOPPING_UNIT_CONFLICT,
            "An active item with that name and unit already exists",
        )
    try:
        async with db.begin_nested():
            row.status = "active"
            row.purchased_at = None
            row.updated_at = utcnow()
            await db.flush()
    except IntegrityError as exc:
        duplicates = await _active_named(db, access, row.normalized_name)
        if any(item.unit_key == row.unit_key for item in duplicates):
            raise ApiError(
                409,
                ErrorCode.SHOPPING_UNIT_CONFLICT,
                "An active item with that name and unit already exists",
            ) from exc
        raise
    return await _item_view(db, access, row)


async def remove(db: AsyncSession, access: ContentAccess, item_id: UUID) -> None:
    row = await _get_item(db, access, item_id, lock=True)
    if row.status == "removed":
        raise ApiError(409, ErrorCode.CONFLICT, "Item is already removed")
    row.status = "removed"
    row.purchased_at = None
    row.updated_at = utcnow()
    await db.flush()
