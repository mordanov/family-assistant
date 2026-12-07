"""Enrollment, device-session and administrator invariants (spec §16.1.1, numbered below)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text

from app.core.config import Settings
from app.domains.identity import audit, bootstrap
from app.main import create_app
from tests.conftest import make_settings

ADMIN_USER = "family-admin"
ADMIN_PASSWORD = "bootstrap-secret-Value-42"
DEVICE = {"name": "Pixel 8", "platform": "android", "os_version": "14", "app_version": "0.2.0"}
API = "/api/v1"


def identity_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "admin_username": ADMIN_USER,
        "admin_bootstrap_password": ADMIN_PASSWORD,
        "secret_key": "test-secret-key-with-at-least-32-characters",
    }
    values.update(overrides)
    return make_settings(**values)


@dataclass
class Env:
    app: Any
    member: AsyncClient
    admin: AsyncClient
    csrf: str

    async def sql(self, statement: str, **params: object) -> list[Any]:
        async with self.app.state.db.engine.begin() as conn:
            result = await conn.execute(text(statement), params)
            return list(result.all()) if result.returns_rows else []


@pytest.fixture
async def env() -> AsyncIterator[Env]:
    settings = identity_settings()
    app = create_app(settings)
    async with app.state.db.engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE refresh_tokens, enrollment_requests, devices, admin_sessions, "
                "audit_events, users, families CASCADE"
            )
        )
    async with app.state.db.sessionmaker() as session:
        await bootstrap.ensure_admin(session, settings)
    transport = ASGITransport(app=app)
    async with (
        AsyncClient(transport=transport, base_url="https://test") as member,
        AsyncClient(transport=transport, base_url="https://test") as admin,
    ):
        login = await admin.post(
            f"{API}/admin/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD}
        )
        assert login.status_code == 200, login.text
        yield Env(app, member, admin, login.json()["csrf_token"])
    await app.state.db.dispose()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def enroll(env: Env, name: str = "Маша", key: uuid.UUID | None = None) -> dict[str, Any]:
    response = await env.member.post(
        f"{API}/auth/enrollment-requests",
        json={"display_name": name, "device": DEVICE},
        headers={"Idempotency-Key": str(key or uuid.uuid4())},
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def admin_post(env: Env, path: str, body: object = None) -> Response:
    return await env.admin.post(f"{API}/admin{path}", json=body, headers={"X-CSRF-Token": env.csrf})


async def approve(
    env: Env, challenge: dict[str, Any], decision: dict[str, Any] | None = None
) -> Response:
    return await admin_post(
        env,
        "/enrollment/approve-by-code",
        {
            "code": challenge["code"],
            "request_id": challenge["request_id"],
            "decision": decision or {"type": "create_member", "display_name": "Маша"},
        },
    )


async def poll(env: Env, challenge: dict[str, Any]) -> Response:
    return await env.member.get(
        f"{API}/auth/enrollment-requests/{challenge['request_id']}/status",
        headers=bearer(challenge["polling_token"]),
    )


async def enrolled_device(
    env: Env, name: str = "Маша", decision: dict[str, Any] | None = None
) -> dict[str, Any]:
    challenge = await enroll(env, name)
    approved = await approve(env, challenge, decision)
    assert approved.status_code == 200, approved.text
    status = await poll(env, challenge)
    assert status.json()["status"] == "approved"
    session: dict[str, Any] = status.json()["session"]
    return session


@pytest.mark.parametrize(
    ("path", "authenticated_status"),
    [
        ("/captures", 200),
        ("/captures/{id}", 404),
        ("/attachments/{id}/content", 404),
        ("/conversations/current", 200),
        ("/conversations/{id}/messages", 404),
        ("/interactions", 200),
        ("/interactions/{id}", 404),
        ("/actions", 200),
        ("/integrations", 501),
    ],
)
async def test_content_routes_require_active_member_session(
    env: Env, path: str, authenticated_status: int
) -> None:
    url = API + path.format(id=uuid.uuid4())
    admin_cookie = {"Cookie": f"miveralta_admin={env.admin.cookies['miveralta_admin']}"}
    for headers in ({}, bearer("invalid-token"), admin_cookie):
        denied = await env.member.get(url, headers=headers)
        assert denied.status_code == 401
        assert denied.json()["error"]["code"] == "unauthorized"

    member = await enrolled_device(env)
    headers = bearer(member["access_token"])
    response = await env.member.get(url, headers=headers)
    assert response.status_code == authenticated_status
    if authenticated_status == 501:
        assert response.json()["error"]["code"] == "not_implemented"

    assert (await env.member.post(f"{API}/auth/logout", headers=headers)).status_code == 204
    revoked = await env.member.get(url, headers=headers)
    assert revoked.status_code == 401
    assert revoked.json()["error"]["code"] == "session_revoked"


async def test_capture_patch_with_original_text_is_rejected(env: Env) -> None:
    member = await enrolled_device(env)
    response = await env.member.patch(
        f"{API}/captures/{uuid.uuid4()}",
        json={"visibility": "private", "text": "rewritten"},
        headers=bearer(member["access_token"]),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


async def test_capture_create_requires_idempotency_key(env: Env) -> None:
    member = await enrolled_device(env)
    response = await env.member.post(
        f"{API}/captures",
        json={"source": "chat_text", "text": "hi", "client_created_at": "2026-12-06T17:00:00Z"},
        headers=bearer(member["access_token"]),
    )
    assert response.status_code == 422
    assert ["header", "Idempotency-Key"] in [d["loc"] for d in response.json()["error"]["details"]]


# --- Happy path ------------------------------------------------------------------------------


async def test_member_enrolls_and_uses_device_session(env: Env) -> None:
    challenge = await enroll(env)
    assert challenge["code"][4] == "-" and len(challenge["code"]) == 14
    assert (await poll(env, challenge)).json()["status"] == "pending"

    pending = await env.admin.get(f"{API}/admin/enrollment/pending")
    assert [p["request_id"] for p in pending.json()] == [challenge["request_id"]]
    assert "code" not in pending.text and challenge["polling_token"] not in pending.text

    looked_up = await admin_post(env, "/enrollment/lookup-by-code", {"code": challenge["code"]})
    assert looked_up.json()["display_name"] == "Маша"
    assert (await approve(env, challenge)).status_code == 200

    session = (await poll(env, challenge)).json()["session"]
    me = await env.member.get(f"{API}/auth/me", headers=bearer(session["access_token"]))
    assert me.status_code == 200
    assert me.json()["user"]["display_name"] == "Маша"
    family = await env.member.get(
        f"{API}/families/current", headers=bearer(session["access_token"])
    )
    assert family.json()["timezone"] == "Europe/Madrid"


async def test_session_is_delivered_once_then_polling_token_is_spent(env: Env) -> None:
    challenge = await enroll(env)
    await approve(env, challenge)
    assert (await poll(env, challenge)).json()["session"] is not None
    again = await poll(env, challenge)
    assert again.status_code == 401
    assert again.json()["error"]["code"] == "unauthorized"


async def test_refresh_rotates_and_reuse_revokes_the_device(env: Env) -> None:
    session = await enrolled_device(env)
    rotated = await env.member.post(
        f"{API}/auth/session/refresh", json={"refresh_token": session["refresh_token"]}
    )
    assert rotated.status_code == 200
    new = rotated.json()
    assert new["refresh_token"] != session["refresh_token"]
    old_access = await env.member.get(f"{API}/auth/me", headers=bearer(session["access_token"]))
    assert old_access.status_code == 401

    reuse = await env.member.post(
        f"{API}/auth/session/refresh", json={"refresh_token": session["refresh_token"]}
    )
    assert reuse.json()["error"]["code"] == "session_revoked"
    for check in (
        await env.member.get(f"{API}/auth/me", headers=bearer(new["access_token"])),
        await env.member.post(
            f"{API}/auth/session/refresh", json={"refresh_token": new["refresh_token"]}
        ),
    ):
        assert check.json()["error"]["code"] == "session_revoked"


async def test_logout_revokes_only_this_device(env: Env) -> None:
    session = await enrolled_device(env)
    out = await env.member.post(f"{API}/auth/logout", headers=bearer(session["access_token"]))
    assert out.status_code == 204
    me = await env.member.get(f"{API}/auth/me", headers=bearer(session["access_token"]))
    assert me.json()["error"]["code"] == "session_revoked"


async def test_replayed_create_reissues_credentials_for_the_same_request(env: Env) -> None:
    key = uuid.uuid4()
    first = await enroll(env, key=key)
    second = await enroll(env, key=key)
    assert second["request_id"] == first["request_id"]
    assert second["code"] != first["code"]
    assert (await poll(env, first)).status_code == 401
    assert (await poll(env, second)).json()["status"] == "pending"
    stale = await admin_post(env, "/enrollment/lookup-by-code", {"code": first["code"]})
    assert stale.status_code == 404

    different = await env.member.post(
        f"{API}/auth/enrollment-requests",
        json={"display_name": "Петя", "device": DEVICE},
        headers={"Idempotency-Key": str(key)},
    )
    assert different.json()["error"]["code"] == "idempotency_key_reused"


async def test_device_can_cancel_and_cannot_be_approved_afterwards(env: Env) -> None:
    challenge = await enroll(env)
    cancel = await env.member.post(
        f"{API}/auth/enrollment-requests/{challenge['request_id']}/cancel",
        headers=bearer(challenge["polling_token"]),
    )
    assert cancel.status_code == 204
    assert (await poll(env, challenge)).json()["status"] == "cancelled"
    assert (await approve(env, challenge)).json()["error"]["code"] == "enrollment_unavailable"


# --- §16.1.1 invariants ----------------------------------------------------------------------


async def test_1_pending_request_cannot_read_or_mutate_family_resources(env: Env) -> None:
    challenge = await enroll(env)
    token = bearer(challenge["polling_token"])
    for method, path in [
        ("GET", "/auth/me"),
        ("GET", "/families/current"),
        ("GET", "/families/current/members"),
        ("GET", "/families/current/settings"),
        ("POST", "/auth/logout"),
    ]:
        response = await env.member.request(method, f"{API}{path}", headers=token)
        assert response.status_code == 401, path


async def test_2_visible_code_is_not_a_credential(env: Env) -> None:
    challenge = await enroll(env)
    code = bearer(challenge["code"])
    status = await env.member.get(
        f"{API}/auth/enrollment-requests/{challenge['request_id']}/status", headers=code
    )
    assert status.status_code == 401
    assert (await env.member.get(f"{API}/auth/me", headers=code)).status_code == 401
    refresh = await env.member.post(
        f"{API}/auth/session/refresh", json={"refresh_token": challenge["code"]}
    )
    assert refresh.status_code == 401


async def test_3_only_an_authenticated_administrator_can_approve_or_reject(env: Env) -> None:
    challenge = await enroll(env)
    session = await enrolled_device(env, "Петя")
    body = {
        "code": challenge["code"],
        "request_id": challenge["request_id"],
        "decision": {"type": "create_member", "display_name": "x"},
    }
    anonymous = await env.member.post(f"{API}/admin/enrollment/approve-by-code", json=body)
    assert anonymous.status_code == 401
    as_device = await env.member.post(
        f"{API}/admin/enrollment/approve-by-code",
        json=body,
        headers=bearer(session["access_token"]),
    )
    assert as_device.status_code == 401
    no_csrf = await env.admin.post(f"{API}/admin/enrollment/approve-by-code", json=body)
    assert no_csrf.status_code == 403
    reject = await env.member.post(
        f"{API}/admin/enrollment/{challenge['request_id']}/reject",
        json={},
        headers=bearer(challenge["polling_token"]),
    )
    assert reject.status_code == 401
    assert (await poll(env, challenge)).json()["status"] == "pending"


async def test_4_approval_is_atomic(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    challenge = await enroll(env, "Атомарный")
    original = audit.record

    def failing_record(*args: Any, **kwargs: Any) -> None:
        if kwargs.get("action") == "enrollment.approved":
            raise RuntimeError("simulated crash before commit")
        original(*args, **kwargs)

    monkeypatch.setattr(audit, "record", failing_record)
    with pytest.raises(RuntimeError):
        await approve(env, challenge, {"type": "create_member", "display_name": "Атомарный"})
    monkeypatch.setattr(audit, "record", original)

    assert await env.sql("SELECT 1 FROM users WHERE display_name = 'Атомарный'") == []
    assert await env.sql("SELECT 1 FROM devices") == []
    assert (await poll(env, challenge)).json()["status"] == "pending"

    approved = await approve(env, challenge, {"type": "create_member", "display_name": "Атомарный"})
    assert approved.status_code == 200
    rows = await env.sql(
        "SELECT r.status, d.user_id, u.display_name FROM enrollment_requests r "
        "JOIN devices d ON d.id = r.device_id JOIN users u ON u.id = d.user_id"
    )
    assert rows == [("approved", uuid.UUID(approved.json()["member"]["id"]), "Атомарный")]
    events = await env.sql("SELECT 1 FROM audit_events WHERE action = 'enrollment.approved'")
    assert len(events) == 1


async def test_5_simultaneous_approvals_win_once(env: Env) -> None:
    challenge = await enroll(env)
    results = await asyncio.gather(*(approve(env, challenge) for _ in range(4)))
    assert sorted(r.status_code for r in results) == [200, 409, 409, 409]
    assert len(await env.sql("SELECT 1 FROM devices")) == 1
    assert len(await env.sql("SELECT 1 FROM users WHERE role = 'member'")) == 1


async def test_6_expired_rejected_cancelled_and_consumed_codes_cannot_be_reused(env: Env) -> None:
    expired, rejected, cancelled, consumed = [await enroll(env, f"P{i}") for i in range(4)]
    await env.sql(
        "UPDATE enrollment_requests SET expires_at = now() - interval '1 second' WHERE id = :id",
        id=uuid.UUID(expired["request_id"]),
    )
    rejection = await admin_post(env, f"/enrollment/{rejected['request_id']}/reject", {})
    assert rejection.status_code == 204
    await env.member.post(
        f"{API}/auth/enrollment-requests/{cancelled['request_id']}/cancel",
        headers=bearer(cancelled["polling_token"]),
    )
    assert (await approve(env, consumed)).status_code == 200

    for challenge in (expired, rejected, cancelled, consumed):
        lookup = await admin_post(env, "/enrollment/lookup-by-code", {"code": challenge["code"]})
        assert lookup.status_code == 404
        assert lookup.json()["error"]["code"] == "enrollment_unavailable"
        assert (await approve(env, challenge)).status_code == 409
        reject = await admin_post(env, f"/enrollment/{challenge['request_id']}/reject", {})
        assert reject.status_code == 409
    assert (await poll(env, expired)).json()["status"] == "expired"
    assert (await poll(env, rejected)).json()["status"] == "rejected"


async def test_7_disabled_user_cannot_refresh_and_loses_every_device(env: Env) -> None:
    first = await enrolled_device(env)
    user_id = first["me"]["user"]["id"]
    second = await enrolled_device(env, decision={"type": "attach_device", "user_id": user_id})
    disabled = await admin_post(env, f"/users/{user_id}/disable")
    assert disabled.json()["status"] == "disabled"
    assert disabled.json()["active_device_count"] == 0
    for session in (first, second):
        me = await env.member.get(f"{API}/auth/me", headers=bearer(session["access_token"]))
        assert me.json()["error"]["code"] == "session_revoked"
        refresh = await env.member.post(
            f"{API}/auth/session/refresh", json={"refresh_token": session["refresh_token"]}
        )
        assert refresh.json()["error"]["code"] == "session_revoked"
    enabled = await admin_post(env, f"/users/{user_id}/enable")
    assert enabled.json()["status"] == "active"
    me = await env.member.get(f"{API}/auth/me", headers=bearer(first["access_token"]))
    assert me.status_code == 401, "re-enabling must not resurrect revoked sessions"


async def test_8_revoking_one_device_keeps_the_other_unless_revoke_all(env: Env) -> None:
    first = await enrolled_device(env)
    user_id = first["me"]["user"]["id"]
    second = await enrolled_device(env, decision={"type": "attach_device", "user_id": user_id})
    revoked = await admin_post(env, f"/devices/{first['me']['device']['id']}/revoke")
    assert revoked.json()["status"] == "revoked"
    assert (
        await env.member.get(f"{API}/auth/me", headers=bearer(first["access_token"]))
    ).status_code == 401
    assert (
        await env.member.get(f"{API}/auth/me", headers=bearer(second["access_token"]))
    ).status_code == 200

    assert (await admin_post(env, f"/users/{user_id}/revoke-sessions")).status_code == 204
    assert (await env.member.get(f"{API}/auth/me", headers=bearer(second["access_token"]))).json()[
        "error"
    ]["code"] == "session_revoked"


async def test_9_a_device_belongs_to_exactly_one_user(env: Env) -> None:
    masha = await enrolled_device(env)
    challenge = await enroll(env, "Маша")
    assert (
        await approve(env, challenge, {"type": "create_member", "display_name": "B"})
    ).is_success
    retarget = await approve(
        env, challenge, {"type": "attach_device", "user_id": masha["me"]["user"]["id"]}
    )
    assert retarget.status_code == 409
    owners = await env.sql("SELECT id, count(DISTINCT user_id) FROM devices GROUP BY id")
    assert len(owners) == 2 and all(count == 1 for _, count in owners)
    devices = await env.admin.get(
        f"{API}/admin/devices", params={"user_id": masha["me"]["user"]["id"]}
    )
    assert [d["id"] for d in devices.json()["items"]] == [masha["me"]["device"]["id"]]


async def test_10_duplicate_display_names_never_merge(env: Env) -> None:
    first = await enrolled_device(env, "Маша")
    second = await enrolled_device(env, "Маша")
    assert first["me"]["user"]["id"] != second["me"]["user"]["id"]
    members = (await env.admin.get(f"{API}/admin/users")).json()["items"]
    assert [m["display_name"] for m in members] == ["Маша", "Маша"]

    attach_to_unknown = await approve(
        env, await enroll(env, "Маша"), {"type": "attach_device", "user_id": str(uuid.uuid4())}
    )
    assert attach_to_unknown.status_code == 404


async def test_11_bootstrap_secret_is_never_exposed_or_overwritten(env: Env) -> None:
    responses = [
        await env.admin.get(f"{API}/admin/auth/me"),
        await env.admin.get(f"{API}/admin/users"),
        await env.admin.get(f"{API}/admin/audit-events"),
        await env.member.get("/openapi.json"),
    ]
    for response in responses:
        assert ADMIN_PASSWORD not in response.text
    [(password_hash,)] = await env.sql(
        "SELECT password_hash FROM users WHERE role = 'administrator'"
    )
    assert password_hash.startswith("$argon2id$") and ADMIN_PASSWORD not in password_hash

    rotated = identity_settings(admin_bootstrap_password="a-different-password-123")
    async with env.app.state.db.sessionmaker() as session:
        assert await bootstrap.ensure_admin(session, rotated) is False
    [(unchanged,)] = await env.sql("SELECT password_hash FROM users WHERE role = 'administrator'")
    assert unchanged == password_hash


async def test_12_administrative_actions_and_failed_attempts_are_audited(env: Env) -> None:
    challenge = await enroll(env)
    wrong = "0000-0000-0000" if challenge["code"] != "0000-0000-0000" else "1111-1111-1111"
    assert (await admin_post(env, "/enrollment/lookup-by-code", {"code": wrong})).status_code == 404
    await approve(env, challenge)
    other = await enroll(env, "Петя")
    await admin_post(env, f"/enrollment/{other['request_id']}/reject", {"reason": "unknown"})

    actions = {
        (row[0], row[1]) for row in await env.sql("SELECT action, outcome FROM audit_events")
    }
    assert {
        ("admin.bootstrapped", "success"),
        ("admin.login_succeeded", "success"),
        ("enrollment.requested", "success"),
        ("enrollment.code_failed", "failure"),
        ("member.created", "success"),
        ("enrollment.approved", "success"),
        ("enrollment.rejected", "success"),
    } <= actions
    log = (await env.admin.get(f"{API}/admin/audit-events")).json()["items"]
    assert log[0]["action"] == "enrollment.rejected"
    assert challenge["code"] not in str(log) and challenge["polling_token"] not in str(log)


# --- Separation of credentials and abuse limits ----------------------------------------------


async def test_admin_session_cannot_use_member_api(env: Env) -> None:
    for path in ("/auth/me", "/families/current"):
        assert (await env.admin.get(f"{API}{path}")).status_code == 401


async def test_device_token_cannot_use_admin_api(env: Env) -> None:
    session = await enrolled_device(env)
    for path in ("/auth/me", "/users", "/enrollment/pending", "/audit-events"):
        response = await env.member.get(
            f"{API}/admin{path}", headers=bearer(session["access_token"])
        )
        assert response.status_code == 401, path


async def test_admin_cookie_is_scoped_and_hardened(env: Env) -> None:
    response = await env.member.post(
        f"{API}/admin/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD}
    )
    cookie = response.headers["set-cookie"].lower()
    for attribute in ("httponly", "secure", "samesite=strict", "path=/api/v1/admin"):
        assert attribute in cookie


async def test_failed_code_attempts_are_limited(env: Env) -> None:
    challenge = await enroll(env)
    codes = [f"{i:04d}-0000-0000" for i in range(10)]
    for code in codes:
        if code != challenge["code"]:
            await admin_post(env, "/enrollment/lookup-by-code", {"code": code})
    locked = await admin_post(env, "/enrollment/lookup-by-code", {"code": challenge["code"]})
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "rate_limited"


async def test_failed_admin_logins_are_limited_and_audited(env: Env) -> None:
    for _ in range(5):
        failed = await env.member.post(
            f"{API}/admin/auth/login", json={"username": ADMIN_USER, "password": "wrong-password"}
        )
        assert failed.status_code == 401
    locked = await env.member.post(
        f"{API}/admin/auth/login", json={"username": ADMIN_USER, "password": ADMIN_PASSWORD}
    )
    assert locked.status_code == 429
    rows = await env.sql("SELECT count(*) FROM audit_events WHERE action = 'admin.login_failed'")
    assert rows == [(5,)]


async def test_admin_logout_revokes_the_session_server_side(env: Env) -> None:
    token = env.admin.cookies["miveralta_admin"]
    assert (await admin_post(env, "/auth/logout")).status_code == 204
    replay = await env.member.get(
        f"{API}/admin/auth/me", headers={"Cookie": f"miveralta_admin={token}"}
    )
    assert replay.status_code == 401
