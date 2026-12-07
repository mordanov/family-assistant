from datetime import UTC, datetime, time, timedelta
from typing import Literal
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.api.v1.schemas.notifications import ReminderAction, ReminderCreate, ReminderRecurrence
from app.core.clock import utcnow
from app.core.errors import ApiError
from app.domains.identity.content_access import ContentAccess
from app.domains.identity.models import Family, User
from app.domains.notifications.models import NotificationDeliveryRow, ReminderRow
from app.domains.notifications.service import (
    apply_reminder_action,
    create_reminder,
    list_reminders,
    next_recurrence_occurrence,
)
from tests.test_identity import Env
from tests.test_identity import env as env


async def test_delivery_occurrence_is_deduplicated_by_recipient_and_channel(
    env: Env,
) -> None:
    async with env.app.state.db.sessionmaker() as db:
        family = Family(name="Reminder test", timezone="Europe/Madrid")
        db.add(family)
        await db.flush()
        member = User(family_id=family.id, display_name="Reminder owner", role="member")
        db.add(member)
        await db.flush()
        reminder = ReminderRow(
            family_id=family.id,
            owner_id=member.id,
            title="Collect parcel",
            due_at=datetime(2026, 12, 8, 9, tzinfo=UTC),
            timezone="Europe/Madrid",
            recipient_type="family",
            recipient_member_id=None,
            status="scheduled",
        )
        db.add(reminder)
        await db.flush()
        occurrence = datetime(2026, 12, 8, 8, tzinfo=UTC)
        db.add(
            NotificationDeliveryRow(
                reminder_id=reminder.id,
                recipient_member_id=member.id,
                channel="push",
                occurrence_at=occurrence,
                status="pending",
            )
        )
        await db.flush()
        db.add(
            NotificationDeliveryRow(
                reminder_id=reminder.id,
                recipient_member_id=member.id,
                channel="push",
                occurrence_at=occurrence,
                status="pending",
            )
        )
        with pytest.raises(IntegrityError):
            await db.flush()
        await db.rollback()


async def test_reminder_recurrence_round_trips_local_wall_time_and_weekdays(env: Env) -> None:
    async with env.app.state.db.sessionmaker() as db:
        family = Family(name="Reminder recurrence", timezone="Europe/Madrid")
        db.add(family)
        await db.flush()
        member = User(family_id=family.id, display_name="Recurrence owner", role="member")
        db.add(member)
        await db.flush()
        access = ContentAccess(family_id=family.id, member_id=member.id)
        request = ReminderCreate(
            title="Water plants",
            due_at=utcnow() + timedelta(days=1),
            timezone="Europe/Madrid",
            recurrence=ReminderRecurrence(frequency="weekly", weekdays=[1, 3, 5]),
        )
        reminder = await create_reminder(db, access, request)
        await db.refresh(reminder)

        assert reminder.recurrence_frequency == "weekly"
        assert reminder.recurrence_weekdays == [1, 3, 5]
        assert reminder.recurrence_time is not None
        assert reminder.recurrence_start_date is not None
        assert reminder.timezone == "Europe/Madrid"


async def test_reminder_action_replay_is_idempotent_and_key_reuse_conflicts(env: Env) -> None:
    async with env.app.state.db.sessionmaker() as db:
        family = Family(name="Reminder action", timezone="Europe/Madrid")
        db.add(family)
        await db.flush()
        member = User(family_id=family.id, display_name="Action owner", role="member")
        db.add(member)
        await db.flush()
        access = ContentAccess(family_id=family.id, member_id=member.id)
        reminder = await create_reminder(
            db,
            access,
            ReminderCreate(
                title="Collect parcel",
                due_at=utcnow() + timedelta(days=1),
                timezone="Europe/Madrid",
            ),
        )
        key = uuid4()
        request = ReminderAction(action="complete")
        completed = await apply_reminder_action(db, access, reminder.id, request, key)
        replay = await apply_reminder_action(db, access, reminder.id, request, key)
        assert replay == completed
        with pytest.raises(ApiError) as error:
            await apply_reminder_action(
                db, access, reminder.id, ReminderAction(action="dismiss"), key
            )
        assert error.value.status_code == 409


async def test_reminder_lists_scope_private_records_to_their_recipient(env: Env) -> None:
    async with env.app.state.db.sessionmaker() as db:
        family = Family(name="Reminder list", timezone="Europe/Madrid")
        db.add(family)
        await db.flush()
        owner = User(family_id=family.id, display_name="List owner", role="member")
        peer = User(family_id=family.id, display_name="List peer", role="member")
        db.add_all([owner, peer])
        await db.flush()
        owner_access = ContentAccess(family_id=family.id, member_id=owner.id)
        peer_access = ContentAccess(family_id=family.id, member_id=peer.id)
        await create_reminder(
            db,
            owner_access,
            ReminderCreate(
                title="Family reminder",
                due_at=utcnow() + timedelta(days=1),
                timezone="Europe/Madrid",
            ),
        )
        await create_reminder(
            db,
            owner_access,
            ReminderCreate(
                title="Private reminder",
                due_at=utcnow() + timedelta(days=1),
                timezone="Europe/Madrid",
                recipient_type="member",
                recipient_member_id=owner.id,
            ),
        )

        owner_page = await list_reminders(db, owner_access, None, 50)
        peer_page = await list_reminders(db, peer_access, None, 50)
        assert {item.title for item in owner_page.items} == {
            "Family reminder",
            "Private reminder",
        }
        assert [item.title for item in peer_page.items] == ["Family reminder"]


@pytest.mark.parametrize(
    ("current", "frequency", "weekdays", "expected"),
    [
        (
            datetime(2026, 3, 28, 1, 30, tzinfo=UTC),
            "daily",
            (),
            datetime(2026, 3, 29, 1, 0, tzinfo=UTC),
        ),
        (
            datetime(2026, 10, 18, 0, 30, tzinfo=UTC),
            "weekly",
            (7,),
            datetime(2026, 10, 25, 0, 30, tzinfo=UTC),
        ),
    ],
)
def test_recurrence_keeps_wall_time_through_dst_transitions(
    current: datetime,
    frequency: Literal["daily", "weekly"],
    weekdays: tuple[int, ...],
    expected: datetime,
) -> None:
    assert (
        next_recurrence_occurrence(
            current_due_at=current,
            timezone="Europe/Madrid",
            frequency=frequency,
            weekdays=weekdays,
            local_time=time(2, 30),
        )
        == expected
    )
