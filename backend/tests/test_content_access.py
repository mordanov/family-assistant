from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from sqlalchemy import MetaData, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, aliased, mapped_column

from app.core.errors import ApiError
from app.domains.identity.content_access import ContentAccess, record_or_404
from app.domains.identity.models import ROLE_ADMIN, ROLE_MEMBER, Family, User
from app.infrastructure.db import Base, Database
from tests.conftest import TEST_DATABASE_URL


class Record(Base):
    __tablename__ = "test_scoped_records"
    __table_args__ = {"prefixes": ["TEMPORARY"]}
    metadata = MetaData()

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    family_id: Mapped[UUID]
    owner_id: Mapped[UUID | None]
    created_by: Mapped[UUID]
    assignee_id: Mapped[UUID | None]
    visibility: Mapped[str]
    payload: Mapped[str]
    target_id: Mapped[UUID | None]


@dataclass
class Records:
    db: AsyncSession
    actors: dict[str, ContentAccess]
    ids: dict[str, UUID]


@pytest.fixture
async def records() -> AsyncIterator[Records]:
    database = Database(TEST_DATABASE_URL)
    try:
        async with database.sessionmaker() as db:
            await (await db.connection()).run_sync(Record.metadata.create_all)
            family = uuid4()
            other_family = uuid4()
            db.add_all(
                Family(id=family_id, name="Test family", timezone="UTC")
                for family_id in (family, other_family)
            )
            await db.flush()
            users = {
                name: User(
                    id=uuid4(),
                    family_id=family_id,
                    display_name=name,
                    status=status,
                    role=role,
                    username=f"admin-{family}" if role == ROLE_ADMIN else None,
                    password_hash="test-hash" if role == ROLE_ADMIN else None,
                )
                for name, family_id, status, role in (
                    ("owner", family, "active", ROLE_MEMBER),
                    ("peer", family, "active", ROLE_MEMBER),
                    ("foreign", other_family, "active", ROLE_MEMBER),
                    ("admin", family, "active", ROLE_ADMIN),
                    ("disabled", family, "disabled", ROLE_MEMBER),
                )
            }
            db.add_all(users.values())
            actors = {name: ContentAccess(user.family_id, user.id) for name, user in users.items()}
            actors["wrong_family"] = ContentAccess(family, users["foreign"].id)

            private_id = uuid4()
            db.add(
                Record(
                    id=private_id,
                    family_id=family,
                    owner_id=users["owner"].id,
                    created_by=users["peer"].id,
                    assignee_id=users["peer"].id,
                    visibility="private",
                    payload="private",
                )
            )
            ids = {"private": private_id}
            for tag, family_id, visibility, owner in (
                ("shared", family, "family", "owner"),
                ("foreign-shared", other_family, "family", "foreign"),
                ("foreign-with-local-owner", other_family, "private", "owner"),
                ("unknown-visibility", family, "unknown", "owner"),
                ("ownerless-private", family, "private", None),
            ):
                ids[tag] = uuid4()
                db.add(
                    Record(
                        id=ids[tag],
                        family_id=family_id,
                        owner_id=users[owner].id if owner else None,
                        created_by=users["owner"].id,
                        visibility=visibility,
                        payload=tag,
                        target_id=private_id if tag == "shared" else None,
                    )
                )
            await db.flush()
            yield Records(db, actors, ids)
    finally:
        await database.dispose()


@pytest.mark.parametrize(
    ("actor", "expected"),
    [
        ("owner", {"shared", "private"}),
        ("peer", {"shared"}),
        ("foreign", {"foreign-shared"}),
        ("admin", set()),
        ("disabled", set()),
        ("wrong_family", set()),
    ],
)
async def test_visible_payloads_are_filtered_by_current_membership_and_ownership(
    records: Records, actor: str, expected: set[str]
) -> None:
    access = records.actors[actor]
    rows = await records.db.scalars(
        select(Record.payload).where(
            access.visible(Record.family_id, Record.visibility, Record.owner_id)
        )
    )
    assert set(rows) == expected


@pytest.mark.parametrize(("actor", "expected"), [("owner", {"shared", "private"}), ("peer", set())])
async def test_read_access_does_not_grant_owner_control(
    records: Records, actor: str, expected: set[str]
) -> None:
    access = records.actors[actor]
    rows = await records.db.scalars(
        select(Record.payload).where(
            access.owned(Record.family_id, Record.visibility, Record.owner_id)
        )
    )
    assert set(rows) == expected


async def test_references_do_not_confer_access_and_denied_targets_look_missing(
    records: Records,
) -> None:
    async def lookup(access: ContentAccess, record_id: UUID) -> Record:
        row = await records.db.scalar(
            select(Record).where(
                Record.id == record_id,
                access.visible(Record.family_id, Record.visibility, Record.owner_id),
            )
        )
        return record_or_404(row)

    peer = records.actors["peer"]
    target_id = (await lookup(peer, records.ids["shared"])).target_id
    assert target_id is not None
    assert (await lookup(records.actors["owner"], target_id)).payload == "private"
    for unavailable_id in (target_id, records.ids["foreign-shared"], uuid4()):
        with pytest.raises(ApiError) as denied:
            await lookup(peer, unavailable_id)
        assert (denied.value.status_code, denied.value.code, denied.value.detail) == (
            404,
            "not_found",
            "Not found",
        )


async def test_context_projection_checks_the_source_and_target(records: Records) -> None:
    target = aliased(Record)
    for member, expected in (("owner", ["private"]), ("peer", []), ("admin", [])):
        access = records.actors[member]
        payloads = await records.db.scalars(
            select(target.payload)
            .select_from(Record)
            .join(target, target.id == Record.target_id)
            .where(
                access.visible(Record.family_id, Record.visibility, Record.owner_id),
                access.visible(target.family_id, target.visibility, target.owner_id),
            )
        )
        assert list(payloads) == expected


async def test_background_scope_checks_membership_when_used(records: Records) -> None:
    access = records.actors["owner"]
    query = select(Record.payload).where(
        Record.id == records.ids["private"],
        access.visible(Record.family_id, Record.visibility, Record.owner_id),
    )
    assert await records.db.scalar(query) == "private"
    owner = await records.db.get_one(User, access.member_id)
    owner.status = "disabled"
    assert await records.db.scalar(query) is None
