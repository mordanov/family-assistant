from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.domains.identity.models import Device, Family, User
from app.domains.identity.sessions import issue
from tests.test_identity import API, Env, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401


async def _foreign_member(env: Env) -> dict[str, str]:
    async with env.app.state.db.sessionmaker.begin() as db:
        family = Family(name="Separate household", timezone="UTC")
        db.add(family)
        await db.flush()
        user = User(family_id=family.id, display_name="Foreign member", role="member")
        db.add(user)
        await db.flush()
        device = Device(
            user_id=user.id,
            name="Foreign phone",
            platform="android",
            app_version="1",
        )
        db.add(device)
        await db.flush()
        issued = await issue(db, env.app.state.settings, device)
        return {
            "access_token": issued.access_token,
            "user_id": str(user.id),
            "device_id": str(device.id),
        }


async def test_reminder_api_defaults_to_family_and_scopes_private_records(
    env: Env,
) -> None:
    identity_env = env
    owner = await enrolled_device(identity_env, "Reminder owner")
    peer = await enrolled_device(identity_env, "Reminder peer")
    owner_headers = bearer(owner["access_token"])
    peer_headers = bearer(peer["access_token"])
    due_at = (datetime.now(UTC) + timedelta(days=1)).isoformat()

    family = await identity_env.member.post(
        f"{API}/reminders",
        headers=owner_headers,
        json={"title": "Family reminder", "due_at": due_at, "timezone": "Europe/Madrid"},
    )
    assert family.status_code == 201, family.text
    assert family.json()["recipient_type"] == "family"
    assert (await identity_env.member.get(f"{API}/reminders", headers=peer_headers)).json()[
        "items"
    ][0]["id"] == family.json()["id"]

    forged_private = await identity_env.member.post(
        f"{API}/reminders",
        headers=owner_headers,
        json={
            "title": "Not mine",
            "due_at": due_at,
            "timezone": "Europe/Madrid",
            "recipient_type": "member",
            "recipient_member_id": peer["me"]["user"]["id"],
        },
    )
    assert forged_private.status_code == 403

    private = await identity_env.member.post(
        f"{API}/reminders",
        headers=owner_headers,
        json={
            "title": "Private reminder",
            "due_at": due_at,
            "timezone": "Europe/Madrid",
            "recipient_type": "member",
            "recipient_member_id": owner["me"]["user"]["id"],
        },
    )
    assert private.status_code == 201, private.text
    assert [
        item["id"]
        for item in (
            await identity_env.member.get(f"{API}/reminders", headers=peer_headers)
        ).json()["items"]
    ] == [family.json()["id"]]

    foreign = await _foreign_member(identity_env)
    foreign_list = await identity_env.member.get(
        f"{API}/reminders", headers=bearer(foreign["access_token"])
    )
    assert foreign_list.json()["items"] == []


async def test_reminder_actions_are_owner_scoped_and_idempotent(env: Env) -> None:
    identity_env = env
    owner = await enrolled_device(identity_env, "Reminder owner")
    peer = await enrolled_device(identity_env, "Reminder peer")
    owner_headers = bearer(owner["access_token"])
    peer_headers = bearer(peer["access_token"])
    created = await identity_env.member.post(
        f"{API}/reminders",
        headers=owner_headers,
        json={
            "title": "Private reminder",
            "due_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            "timezone": "Europe/Madrid",
            "recipient_type": "member",
            "recipient_member_id": owner["me"]["user"]["id"],
        },
    )
    reminder_id = created.json()["id"]

    key = str(uuid4())
    action = {
        "action": "snooze",
        "snooze_until": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
    }
    denied = await identity_env.member.post(
        f"{API}/reminders/{reminder_id}/actions",
        headers={**peer_headers, "Idempotency-Key": key},
        json=action,
    )
    assert denied.status_code == 404

    first = await identity_env.member.post(
        f"{API}/reminders/{reminder_id}/actions",
        headers={**owner_headers, "Idempotency-Key": key},
        json=action,
    )
    replay = await identity_env.member.post(
        f"{API}/reminders/{reminder_id}/actions",
        headers={**owner_headers, "Idempotency-Key": key},
        json=action,
    )
    assert first.status_code == replay.status_code == 200
    assert first.json() == replay.json()
    assert datetime.fromisoformat(
        first.json()["due_at"].replace("Z", "+00:00")
    ) == datetime.fromisoformat(action["snooze_until"])


async def test_preferences_registration_and_logout_disable_push(env: Env) -> None:
    identity_env = env
    member = await enrolled_device(identity_env, "Notification member")
    headers = bearer(member["access_token"])

    default = await identity_env.member.get(f"{API}/notifications/preferences", headers=headers)
    assert default.status_code == 200
    assert default.json()["push_enabled"] is False

    updated = await identity_env.member.patch(
        f"{API}/notifications/preferences",
        headers=headers,
        json={
            "push_enabled": True,
            "timezone": "Europe/Madrid",
            "quiet_start": "22:00:00",
            "quiet_end": "07:00:00",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["push_enabled"] is True

    denied = await identity_env.member.put(
        f"{API}/notifications/device-token",
        headers=headers,
        json={"permission": "denied", "token": None},
    )
    assert denied.status_code == 200
    assert denied.json()["permission"] == "denied"

    registered = await identity_env.member.put(
        f"{API}/notifications/device-token",
        headers=headers,
        json={"token": "token-for-authenticated-device", "permission": "granted"},
    )
    assert registered.status_code == 200
    assert registered.json()["permission"] == "granted"
    assert "token-for-authenticated-device" not in registered.text

    assert (
        await identity_env.member.post(f"{API}/auth/logout", headers=headers)
    ).status_code == 204
    rows = await identity_env.sql(
        "SELECT status, token FROM push_registrations WHERE device_id = :device_id",
        device_id=member["me"]["device"]["id"],
    )
    assert rows == [("disabled", None)]


async def test_reminder_and_notification_history_are_member_scoped(env: Env) -> None:
    identity_env = env
    owner = await enrolled_device(identity_env, "History owner")
    peer = await enrolled_device(identity_env, "History peer")
    headers = bearer(owner["access_token"])
    created = await identity_env.member.post(
        f"{API}/reminders",
        headers=headers,
        json={
            "title": "History reminder",
            "due_at": (datetime.now(UTC) + timedelta(minutes=1)).isoformat(),
            "timezone": "Europe/Madrid",
        },
    )
    reminder_id = created.json()["id"]

    rows = await identity_env.sql(
        "SELECT id, family_id FROM reminders WHERE id = :id",
        id=reminder_id,
    )
    reminder_uuid, family_uuid = rows[0]
    delivery_id = uuid4()
    await identity_env.sql(
        "INSERT INTO notification_deliveries "
        "(id, reminder_id, recipient_member_id, channel, occurrence_at, notification_id, status) "
        "VALUES (:id, :reminder_id, :recipient, 'push', :occurrence, :notification, 'failed')",
        id=delivery_id,
        reminder_id=reminder_uuid,
        recipient=owner["me"]["user"]["id"],
        occurrence=datetime.now(UTC),
        notification=uuid4(),
    )

    owner_history = await identity_env.member.get(f"{API}/notifications", headers=headers)
    assert owner_history.status_code == 200
    assert owner_history.json()["items"][0]["reminder_id"] == reminder_id
    peer_history = await identity_env.member.get(
        f"{API}/notifications", headers=bearer(peer["access_token"])
    )
    assert peer_history.json()["items"] == []
