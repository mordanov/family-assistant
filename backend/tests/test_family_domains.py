import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID, uuid4

from httpx import Response

from app.domains.ideas.models import IdeaRow
from app.domains.identity.models import Family, User
from app.domains.shopping.models import ShoppingItemRow
from tests.test_captures import PAYLOAD
from tests.test_identity import API, Env, bearer, enrolled_device  # noqa: F401
from tests.test_identity import env as env


def _json_object(response: Response) -> dict[str, Any]:
    body = response.json()
    assert isinstance(body, dict)
    return cast(dict[str, Any], body)


async def _capture(env: Env, token: str, text: str, visibility: str = "family") -> dict[str, Any]:
    response = await env.member.post(
        f"{API}/captures",
        json={**PAYLOAD, "text": text, "visibility": visibility},
        headers={**bearer(token), "Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 202, response.text
    return _json_object(response)


def _idempotency() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


async def _foreign_references(env: Env) -> tuple[str, str]:
    async with env.app.state.db.sessionmaker() as db:
        family = Family(name="Other family", timezone="UTC")
        db.add(family)
        await db.flush()
        member = User(family_id=family.id, display_name="Other member", role="member")
        db.add(member)
        await db.flush()
        idea = IdeaRow(
            family_id=family.id,
            owner_id=member.id,
            created_by=member.id,
            title="Other family's idea",
            description=None,
            visibility="family",
            tags=[],
            idempotency_key=uuid4(),
            request_hash="0" * 64,
        )
        db.add(idea)
        await db.flush()
        await db.commit()
        return str(member.id), str(idea.id)


async def test_ideas_enforce_owner_and_family_visibility(env: Env) -> None:
    owner = await enrolled_device(env, "Idea owner")
    peer = await enrolled_device(env, "Idea peer")
    owner_headers = bearer(owner["access_token"])
    peer_headers = bearer(peer["access_token"])

    family_idea_response = await env.member.post(
        f"{API}/ideas",
        json={
            "title": "Shared fennel seeds",
            "visibility": "family",
        },
        headers={**owner_headers, **_idempotency()},
    )
    assert family_idea_response.status_code == 201, family_idea_response.text
    family_idea = family_idea_response.json()
    idea_provenance = await env.sql(
        "SELECT created_by, owner_id FROM ideas WHERE id = :idea_id",
        idea_id=UUID(family_idea["id"]),
    )
    member_id = UUID(owner["me"]["user"]["id"])
    assert idea_provenance == [(member_id, member_id)]
    peer_idea = await env.member.get(f"{API}/ideas/{family_idea['id']}", headers=peer_headers)
    assert peer_idea.status_code == 200
    assert peer_idea.json()["title"] == "Shared fennel seeds"

    private_idea_response = await env.member.post(
        f"{API}/ideas",
        json={
            "title": "Owner-only idea",
            "visibility": "private",
        },
        headers={**owner_headers, **_idempotency()},
    )
    assert private_idea_response.status_code == 201, private_idea_response.text
    private_idea = private_idea_response.json()
    assert (
        await env.member.get(f"{API}/ideas/{private_idea['id']}", headers=owner_headers)
    ).status_code == 200
    assert (
        await env.member.get(f"{API}/ideas/{private_idea['id']}", headers=peer_headers)
    ).status_code == 404
    peer_list = await env.member.get(f"{API}/ideas", headers=peer_headers)
    assert peer_list.status_code == 200
    assert [idea["id"] for idea in peer_list.json()["items"]] == [family_idea["id"]]


async def test_trip_rejects_references_from_another_family(env: Env) -> None:
    owner = await enrolled_device(env, "Trip owner")
    foreign_member_id, foreign_idea_id = await _foreign_references(env)
    persisted = await env.sql(
        "SELECT u.id FROM users u JOIN ideas i ON i.family_id = u.family_id "
        "WHERE u.id = :member_id AND i.id = :idea_id",
        member_id=UUID(foreign_member_id),
        idea_id=UUID(foreign_idea_id),
    )
    assert len(persisted) == 1
    response = await env.member.post(
        f"{API}/trips",
        json={
            "destination": "Outside family",
            "participant_ids": [foreign_member_id],
            "idea_ids": [foreign_idea_id],
        },
        headers={**bearer(owner["access_token"]), **_idempotency()},
    )
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "not_found"


async def test_idea_and_trip_lists_search_matching_domain_text(env: Env) -> None:
    owner = await enrolled_device(env, "Domain search owner")
    headers = bearer(owner["access_token"])
    for title in ("Fennel seeds from Russia", "Weekend groceries"):
        response = await env.member.post(
            f"{API}/ideas",
            json={"title": title},
            headers={**headers, **_idempotency()},
        )
        assert response.status_code == 201, response.text
    for destination in ("Russia", "Barcelona"):
        response = await env.member.post(
            f"{API}/trips",
            json={"destination": destination},
            headers={**headers, **_idempotency()},
        )
        assert response.status_code == 201, response.text

    ideas = await env.member.get(f"{API}/ideas", params={"q": "fennel"}, headers=headers)
    trips = await env.member.get(f"{API}/trips", params={"q": "russ"}, headers=headers)

    assert [row["title"] for row in ideas.json()["items"]] == ["Fennel seeds from Russia"]
    assert [row["destination"] for row in trips.json()["items"]] == ["Russia"]


async def test_private_capture_cannot_be_exposed_through_a_family_idea(env: Env) -> None:
    owner = await enrolled_device(env, "Capture owner")
    peer = await enrolled_device(env, "Capture peer")
    private_capture = await _capture(
        env, owner["access_token"], "Private note about fennel seeds", visibility="private"
    )
    response = await env.member.post(
        f"{API}/ideas",
        json={
            "title": "Shared idea",
            "visibility": "family",
            "source_capture_ids": [private_capture["id"]],
        },
        headers={**bearer(owner["access_token"]), **_idempotency()},
    )
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "not_found"
    assert (
        await env.member.get(
            f"{API}/captures/{private_capture['id']}", headers=bearer(peer["access_token"])
        )
    ).status_code == 404


async def test_trip_date_edits_append_each_change_to_history(env: Env) -> None:
    owner = await enrolled_device(env, "Trip owner")
    owner_headers = bearer(owner["access_token"])
    trip_response = await env.member.post(
        f"{API}/trips",
        json={
            "destination": "Russia",
            "start_date": "2027-07-01",
            "end_date": "2027-07-12",
        },
        headers={**owner_headers, **_idempotency()},
    )
    assert trip_response.status_code == 201, trip_response.text
    trip = trip_response.json()
    updated = await env.member.patch(
        f"{API}/trips/{trip['id']}",
        json={"start_date": "2027-07-03", "end_date": "2027-07-15"},
        headers=owner_headers,
    )
    assert updated.status_code == 200, updated.text
    updated_again = await env.member.patch(
        f"{API}/trips/{trip['id']}",
        json={"start_date": "2027-07-05", "end_date": "2027-07-18"},
        headers=owner_headers,
    )
    assert updated_again.status_code == 200, updated_again.text
    assert (updated_again.json()["start_date"], updated_again.json()["end_date"]) == (
        "2027-07-05",
        "2027-07-18",
    )
    history = await env.member.get(f"{API}/trips/{trip['id']}/history", headers=owner_headers)
    assert history.status_code == 200
    assert len(history.json()) == 2
    assert {
        (row["old_start_date"], row["old_end_date"], row["new_start_date"], row["new_end_date"])
        for row in history.json()
    } == {
        ("2027-07-01", "2027-07-12", "2027-07-03", "2027-07-15"),
        ("2027-07-03", "2027-07-15", "2027-07-05", "2027-07-18"),
    }


async def test_idea_and_trip_required_fields_cannot_be_cleared_with_null(env: Env) -> None:
    owner = await enrolled_device(env, "Patch owner")
    headers = bearer(owner["access_token"])
    idea = await env.member.post(
        f"{API}/ideas",
        json={"title": "Keep a title"},
        headers={**headers, **_idempotency()},
    )
    assert idea.status_code == 201, idea.text
    clear_title = await env.member.patch(
        f"{API}/ideas/{idea.json()['id']}",
        json={"title": None},
        headers=headers,
    )
    assert clear_title.status_code == 422, clear_title.text

    trip = await env.member.post(
        f"{API}/trips",
        json={"destination": "Keep a destination"},
        headers={**headers, **_idempotency()},
    )
    assert trip.status_code == 201, trip.text
    clear_destination = await env.member.patch(
        f"{API}/trips/{trip.json()['id']}",
        json={"destination": None},
        headers=headers,
    )
    assert clear_destination.status_code == 422, clear_destination.text


async def test_trip_preparation_items_can_be_packed_without_losing_status_on_edit(
    env: Env,
) -> None:
    owner = await enrolled_device(env, "Trip prep owner")
    headers = bearer(owner["access_token"])
    created = await env.member.post(
        f"{API}/trips",
        json={
            "destination": "Madrid",
            "preparation_items": [{"name": "Passport"}],
        },
        headers={**headers, **_idempotency()},
    )
    assert created.status_code == 201, created.text
    trip = created.json()
    trip_provenance = await env.sql(
        "SELECT created_by, owner_id FROM trips WHERE id = :trip_id",
        trip_id=UUID(trip["id"]),
    )
    member_id = UUID(owner["me"]["user"]["id"])
    assert trip_provenance == [(member_id, member_id)]
    item = trip["preparation_items"][0]
    packed = await env.member.patch(
        f"{API}/trips/{trip['id']}/preparation/{item['id']}",
        json={"status": "packed"},
        headers=headers,
    )
    assert packed.status_code == 200, packed.text
    assert packed.json() == {"id": item["id"], "name": "Passport", "status": "packed"}

    updated = await env.member.patch(
        f"{API}/trips/{trip['id']}",
        json={
            "destination": "Barcelona",
            "preparation_items": [{"name": "Passport"}, {"name": "Charger"}],
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert {(item["name"], item["status"]) for item in updated.json()["preparation_items"]} == {
        ("Passport", "packed"),
        ("Charger", "needed"),
    }


async def test_assigned_task_exposes_only_that_task_and_supports_reopen(env: Env) -> None:
    owner = await enrolled_device(env, "Task owner")
    assignee = await enrolled_device(env, "Task assignee")
    owner_headers = bearer(owner["access_token"])
    assignee_headers = bearer(assignee["access_token"])

    private_response = await env.member.post(
        f"{API}/tasks",
        json={"title": "Private task", "visibility": "private", "priority": "normal"},
        headers={**owner_headers, **_idempotency()},
    )
    assert private_response.status_code == 201, private_response.text
    private_task = private_response.json()

    assigned_response = await env.member.post(
        f"{API}/tasks",
        json={
            "title": "Pack fennel seeds",
            "visibility": "private",
            "assignee_id": assignee["me"]["user"]["id"],
            "assignment_confirmation": {
                "task_title": "Pack fennel seeds",
                "assignee_id": assignee["me"]["user"]["id"],
            },
            "priority": "high",
        },
        headers={**owner_headers, **_idempotency()},
    )
    assert assigned_response.status_code == 201, assigned_response.text
    assigned_task = assigned_response.json()
    task_provenance = await env.sql(
        "SELECT created_by, owner_id FROM tasks WHERE id = :task_id",
        task_id=UUID(assigned_task["id"]),
    )
    owner_id = UUID(owner["me"]["user"]["id"])
    assert assigned_task["can_edit"] is True
    assert assigned_task["can_update_status"] is True
    assert task_provenance == [(owner_id, owner_id)]
    assigned_detail = await env.member.get(
        f"{API}/tasks/{assigned_task['id']}",
        headers=assignee_headers,
    )
    assert assigned_detail.status_code == 200
    assert assigned_detail.json()["can_edit"] is False
    assert assigned_detail.json()["can_update_status"] is True
    assert (
        await env.member.get(f"{API}/tasks/{private_task['id']}", headers=assignee_headers)
    ).status_code == 404
    assignee_tasks = await env.member.get(f"{API}/tasks", headers=assignee_headers)
    assert assignee_tasks.status_code == 200
    assert [task["id"] for task in assignee_tasks.json()["items"]] == [assigned_task["id"]]

    cancelled_by_assignee = await env.member.patch(
        f"{API}/tasks/{assigned_task['id']}",
        json={"status": "cancelled"},
        headers=assignee_headers,
    )
    assert cancelled_by_assignee.status_code == 403
    still_open = await env.member.get(
        f"{API}/tasks/{assigned_task['id']}",
        headers=owner_headers,
    )
    assert still_open.status_code == 200
    assert still_open.json()["status"] == "open"

    completed = await env.member.patch(
        f"{API}/tasks/{assigned_task['id']}",
        json={"status": "completed"},
        headers=assignee_headers,
    )
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    reopened = await env.member.patch(
        f"{API}/tasks/{assigned_task['id']}",
        json={"status": "open"},
        headers=assignee_headers,
    )
    assert reopened.status_code == 200
    assert reopened.json()["status"] == "open"


async def test_task_assignment_requires_matching_owner_confirmation(env: Env) -> None:
    owner = await enrolled_device(env, "Task owner")
    assignee = await enrolled_device(env, "Task assignee")
    headers = {**bearer(owner["access_token"]), **_idempotency()}
    body = {
        "title": "Pack the bag",
        "assignee_id": assignee["me"]["user"]["id"],
        "visibility": "private",
    }

    missing = await env.member.post(f"{API}/tasks", json=body, headers=headers)
    assert missing.status_code == 409, missing.text
    assert missing.json()["error"]["code"] == "task_assignment_confirmation_required"

    body["assignment_confirmation"] = {
        "task_title": "Different task",
        "assignee_id": assignee["me"]["user"]["id"],
    }
    mismatched = await env.member.post(
        f"{API}/tasks",
        json=body,
        headers={**bearer(owner["access_token"]), **_idempotency()},
    )
    assert mismatched.status_code == 409, mismatched.text
    assert mismatched.json()["error"]["code"] == "task_assignment_confirmation_required"


async def test_task_update_requires_confirmation_for_new_assignee(env: Env) -> None:
    owner = await enrolled_device(env, "Task owner")
    assignee = await enrolled_device(env, "Task assignee")
    created = await env.member.post(
        f"{API}/tasks",
        json={"title": "Pack the bag"},
        headers={**bearer(owner["access_token"]), **_idempotency()},
    )
    assert created.status_code == 201, created.text
    task_id = created.json()["id"]
    headers = bearer(owner["access_token"])
    assignee_id = assignee["me"]["user"]["id"]

    missing = await env.member.patch(
        f"{API}/tasks/{task_id}",
        json={"assignee_id": assignee_id},
        headers=headers,
    )
    assert missing.status_code == 409, missing.text
    assert missing.json()["error"]["code"] == "task_assignment_confirmation_required"

    confirmed = await env.member.patch(
        f"{API}/tasks/{task_id}",
        json={
            "title": "Pack the bag",
            "assignee_id": assignee_id,
            "assignment_confirmation": {
                "task_title": "Pack the bag",
                "assignee_id": assignee_id,
            },
        },
        headers=headers,
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["assignee_id"] == assignee_id


async def test_shopping_items_record_creator_and_family_visibility(env: Env) -> None:
    member = await enrolled_device(env, "Shopping member")
    response = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "Milk"},
        headers={**bearer(member["access_token"]), **_idempotency()},
    )
    assert response.status_code == 201, response.text
    provenance = await env.sql(
        "SELECT created_by, visibility FROM shopping_items WHERE id = :item_id",
        item_id=UUID(response.json()["id"]),
    )
    member_id = UUID(member["me"]["user"]["id"])
    assert provenance == [(member_id, "family")]


async def test_shopping_list_reads_are_cursor_paginated(env: Env) -> None:
    member = await enrolled_device(env, "Shopping pager")
    headers = bearer(member["access_token"])
    for name in ("Milk", "Bread", "Eggs"):
        added = await env.member.post(
            f"{API}/shopping/items",
            json={"name": name},
            headers={**headers, **_idempotency()},
        )
        assert added.status_code == 201, added.text

    first = await env.member.get(f"{API}/shopping", params={"limit": 2}, headers=headers)
    assert first.status_code == 200, first.text
    assert len(first.json()["items"]) == 2
    assert first.json()["next_cursor"] is not None
    second = await env.member.get(
        f"{API}/shopping",
        params={"limit": 2, "cursor": first.json()["next_cursor"]},
        headers=headers,
    )
    assert second.status_code == 200, second.text
    assert len(second.json()["items"]) == 1
    assert second.json()["next_cursor"] is None
    assert len({item["id"] for item in first.json()["items"] + second.json()["items"]}) == 3


async def test_task_creation_rejects_an_inactive_assignee(env: Env) -> None:
    owner = await enrolled_device(env, "Task owner")
    former_assignee = await enrolled_device(env, "Inactive assignee")
    inactive_id = UUID(former_assignee["me"]["user"]["id"])
    await env.sql(
        "UPDATE users SET status = 'disabled' WHERE id = :member_id",
        member_id=inactive_id,
    )
    response = await env.member.post(
        f"{API}/tasks",
        json={
            "title": "Assign only to active members",
            "assignee_id": str(inactive_id),
            "visibility": "private",
        },
        headers={**bearer(owner["access_token"]), **_idempotency()},
    )
    assert response.status_code == 404, response.text
    assert response.json()["error"]["code"] == "not_found"


async def test_assignee_can_change_status_but_not_task_definition(env: Env) -> None:
    owner = await enrolled_device(env, "Task owner")
    assignee = await enrolled_device(env, "Task assignee")
    created = await env.member.post(
        f"{API}/tasks",
        json={
            "title": "Pack the bag",
            "assignee_id": assignee["me"]["user"]["id"],
            "assignment_confirmation": {
                "task_title": "Pack the bag",
                "assignee_id": assignee["me"]["user"]["id"],
            },
            "visibility": "private",
        },
        headers={**bearer(owner["access_token"]), **_idempotency()},
    )
    assert created.status_code == 201, created.text

    changed_title = await env.member.patch(
        f"{API}/tasks/{created.json()['id']}",
        json={"title": "Change the owner's plan"},
        headers=bearer(assignee["access_token"]),
    )
    assert changed_title.status_code == 403, changed_title.text
    completed = await env.member.patch(
        f"{API}/tasks/{created.json()['id']}",
        json={"status": "completed"},
        headers=bearer(assignee["access_token"]),
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "completed"


async def test_task_due_instant_retains_temporal_provenance(env: Env) -> None:
    owner = await enrolled_device(env, "Task owner")
    response = await env.member.post(
        f"{API}/tasks",
        json={
            "title": "Leave for the airport",
            "due_date": "2027-03-28",
            "due_at": "2027-03-28T07:30:00+02:00",
            "due_timezone": "Europe/Madrid",
            "temporal_phrase": "at half past seven on the morning of March 28",
            "temporal_resolution_version": "temporal-v1",
        },
        headers={**bearer(owner["access_token"]), **_idempotency()},
    )
    assert response.status_code == 201, response.text
    task = response.json()
    assert datetime.fromisoformat(task["due_at"]).astimezone(UTC) == datetime(
        2027, 3, 28, 5, 30, tzinfo=UTC
    )
    assert task["due_timezone"] == "Europe/Madrid"
    assert task["temporal_phrase"] == "at half past seven on the morning of March 28"
    assert task["temporal_resolution_version"] == "temporal-v1"


async def test_duplicate_shopping_adds_do_not_change_quantity_and_units_need_choice(
    env: Env,
) -> None:
    first = await enrolled_device(env, "Shopping member one")
    second = await enrolled_device(env, "Shopping member two")
    first_headers = bearer(first["access_token"])
    second_headers = bearer(second["access_token"])

    initial = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "milk", "quantity": 2, "unit": "l"},
        headers={**first_headers, **_idempotency()},
    )
    assert initial.status_code == 201, initial.text
    original = initial.json()

    async def add_again(token: str, name: str, quantity: int, unit: str) -> dict[str, Any]:
        response = await env.member.post(
            f"{API}/shopping/items",
            json={"name": name, "quantity": quantity, "unit": unit},
            headers={**bearer(token), **_idempotency()},
        )
        assert response.status_code == 200, response.text
        return _json_object(response)

    duplicates = await asyncio.gather(
        add_again(first["access_token"], " Milk ", 8, "liter"),
        add_again(second["access_token"], "MILK", 10, "L"),
    )
    assert {item["id"] for item in duplicates} == {original["id"]}
    assert {Decimal(str(item["quantity"])) for item in duplicates} == {Decimal("2")}

    async def add_racing_item(token: str) -> dict[str, Any]:
        response = await env.member.post(
            f"{API}/shopping/items",
            json={"name": "eggs", "quantity": 3, "unit": "each"},
            headers={**bearer(token), **_idempotency()},
        )
        assert response.status_code in {200, 201}, response.text
        return _json_object(response)

    raced = await asyncio.gather(
        add_racing_item(first["access_token"]),
        add_racing_item(second["access_token"]),
    )
    assert raced[0]["id"] == raced[1]["id"]
    rows = await env.sql(
        "SELECT quantity FROM shopping_items WHERE family_id = :family_id "
        "AND normalized_name = 'eggs' AND status = 'active'",
        family_id=UUID(first["me"]["family"]["id"]),
    )
    assert len(rows) == 1
    assert Decimal(str(rows[0][0])) == Decimal("3")

    conflict = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "milk", "quantity": 1, "unit": "bottle"},
        headers={**second_headers, **_idempotency()},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "shopping_unit_conflict"

    use_existing = await env.member.post(
        f"{API}/shopping/items",
        json={
            "name": "milk",
            "quantity": 1,
            "unit": "bottle",
            "unit_conflict_choice": "use_existing_unit",
            "existing_item_id": original["id"],
        },
        headers={**second_headers, **_idempotency()},
    )
    assert use_existing.status_code == 200, use_existing.text
    assert use_existing.json()["id"] == original["id"]
    assert Decimal(str(use_existing.json()["quantity"])) == Decimal("2")

    separate = await env.member.post(
        f"{API}/shopping/items",
        json={
            "name": "milk",
            "quantity": 1,
            "unit": "bottle",
            "unit_conflict_choice": "keep_separate",
        },
        headers={**second_headers, **_idempotency()},
    )
    assert separate.status_code == 201, separate.text
    assert separate.json()["id"] != original["id"]

    purchased = await env.member.post(
        f"{API}/shopping/items/{original['id']}/purchase", headers=second_headers
    )
    assert purchased.status_code == 200
    assert purchased.json()["status"] == "purchased"
    undone = await env.member.post(
        f"{API}/shopping/items/{original['id']}/undo", headers=second_headers
    )
    assert undone.status_code == 200
    assert undone.json()["status"] == "active"


async def test_shopping_concurrent_different_unit_add_requires_choice(env: Env) -> None:
    first = await enrolled_device(env, "Shopping unit race one")
    second = await enrolled_device(env, "Shopping unit race two")

    async def add(unit: str, token: str) -> Response:
        return await env.member.post(
            f"{API}/shopping/items",
            json={"name": "olive oil", "unit": unit},
            headers={**bearer(token), **_idempotency()},
        )

    responses = await asyncio.gather(
        add("liter", first["access_token"]),
        add("bottle", second["access_token"]),
    )
    assert sorted(response.status_code for response in responses) == [201, 409]
    conflict = next(response for response in responses if response.status_code == 409)
    assert conflict.json()["error"]["code"] == "shopping_unit_conflict"

    rows = await env.sql(
        "SELECT unit_key FROM shopping_items WHERE family_id = :family_id "
        "AND normalized_name = 'olive oil' AND status = 'active'",
        family_id=UUID(first["me"]["family"]["id"]),
    )
    assert len(rows) == 1


async def test_deduped_shopping_add_is_idempotent_after_removal(env: Env) -> None:
    owner = await enrolled_device(env, "Shopping idempotency owner")
    peer = await enrolled_device(env, "Shopping idempotency peer")
    original = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "milk", "quantity": "2", "unit": "l"},
        headers={**bearer(owner["access_token"]), **_idempotency()},
    )
    assert original.status_code == 201, original.text

    duplicate_body = {"name": " Milk ", "quantity": "8", "unit": "liter"}
    duplicate_key = str(uuid4())
    duplicate_headers = {
        **bearer(peer["access_token"]),
        "Idempotency-Key": duplicate_key,
    }
    duplicate = await env.member.post(
        f"{API}/shopping/items", json=duplicate_body, headers=duplicate_headers
    )
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["id"] == original.json()["id"]
    assert Decimal(str(duplicate.json()["quantity"])) == Decimal("2")

    replay = await env.member.post(
        f"{API}/shopping/items", json=duplicate_body, headers=duplicate_headers
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == original.json()["id"]

    mismatch = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "tomatoes", "quantity": "1", "unit": "each"},
        headers=duplicate_headers,
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "idempotency_key_reused"

    removed = await env.member.delete(
        f"{API}/shopping/items/{original.json()['id']}",
        headers=bearer(peer["access_token"]),
    )
    assert removed.status_code == 204
    replay_after_removal = await env.member.post(
        f"{API}/shopping/items", json=duplicate_body, headers=duplicate_headers
    )
    assert replay_after_removal.status_code == 200, replay_after_removal.text
    assert replay_after_removal.json()["id"] == original.json()["id"]
    assert replay_after_removal.json()["status"] == "removed"


async def test_shopping_list_supports_replay_edit_purchase_undo_and_remove(env: Env) -> None:
    owner = await enrolled_device(env, "Shopping list owner")
    peer = await enrolled_device(env, "Shopping list peer")
    owner_headers = bearer(owner["access_token"])
    peer_headers = bearer(peer["access_token"])
    body = {"name": "  whole milk ", "quantity": "2", "unit": "l"}
    key = str(uuid4())

    created = await env.member.post(
        f"{API}/shopping/items",
        json=body,
        headers={**owner_headers, "Idempotency-Key": key},
    )
    assert created.status_code == 201, created.text

    replay = await env.member.post(
        f"{API}/shopping/items",
        json=body,
        headers={**owner_headers, "Idempotency-Key": key},
    )
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == created.json()["id"]

    mismatch = await env.member.post(
        f"{API}/shopping/items",
        json={**body, "quantity": "3"},
        headers={**owner_headers, "Idempotency-Key": key},
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "idempotency_key_reused"

    listed = await env.member.get("/api/v1/shopping", headers=peer_headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["id"] == owner["me"]["family"]["id"]
    assert [item["id"] for item in listed.json()["items"]] == [created.json()["id"]]

    edited = await env.member.patch(
        f"{API}/shopping/items/{created.json()['id']}",
        json={"name": "whole milk", "quantity": "4", "category": "Dairy"},
        headers=peer_headers,
    )
    assert edited.status_code == 200, edited.text
    assert Decimal(str(edited.json()["quantity"])) == Decimal("4")
    assert edited.json()["category"] == "Dairy"

    purchased = await env.member.post(
        f"{API}/shopping/items/{created.json()['id']}/purchase", headers=peer_headers
    )
    assert purchased.status_code == 200
    assert purchased.json()["status"] == "purchased"
    undone = await env.member.post(
        f"{API}/shopping/items/{created.json()['id']}/undo", headers=peer_headers
    )
    assert undone.status_code == 200
    assert undone.json()["status"] == "active"

    removed = await env.member.delete(
        f"{API}/shopping/items/{created.json()['id']}", headers=peer_headers
    )
    assert removed.status_code == 204
    final_list = await env.member.get("/api/v1/shopping", headers=peer_headers)
    assert final_list.status_code == 200, final_list.text
    assert [item["status"] for item in final_list.json()["items"]] == ["removed"]

    restored = await env.member.post(
        f"{API}/shopping/items/{created.json()['id']}/undo", headers=peer_headers
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["status"] == "active"


async def test_shopping_source_capture_visibility_is_enforced_on_links_and_reads(
    env: Env,
) -> None:
    owner = await enrolled_device(env, "Shopping source owner")
    peer = await enrolled_device(env, "Shopping source peer")
    owner_headers = bearer(owner["access_token"])
    peer_headers = bearer(peer["access_token"])
    shared_capture = await _capture(env, owner["access_token"], "Shared shopping source")
    private_capture = await _capture(
        env, owner["access_token"], "Private shopping source", visibility="private"
    )

    linked = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "apples", "source_capture_id": shared_capture["id"]},
        headers={**owner_headers, **_idempotency()},
    )
    assert linked.status_code == 201, linked.text

    denied = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "pears", "source_capture_id": private_capture["id"]},
        headers={**peer_headers, **_idempotency()},
    )
    assert denied.status_code == 404

    hidden_source = await env.member.patch(
        f"{API}/captures/{shared_capture['id']}",
        json={"visibility": "private"},
        headers=owner_headers,
    )
    assert hidden_source.status_code == 200, hidden_source.text

    owner_list = await env.member.get("/api/v1/shopping", headers=owner_headers)
    peer_list = await env.member.get("/api/v1/shopping", headers=peer_headers)
    owner_item = next(
        item for item in owner_list.json()["items"] if item["id"] == linked.json()["id"]
    )
    peer_item = next(
        item for item in peer_list.json()["items"] if item["id"] == linked.json()["id"]
    )
    assert owner_item["source_capture"]["id"] == shared_capture["id"]
    assert peer_item["source_capture"] is None


async def test_shopping_patch_rejects_null_name_and_quantity(env: Env) -> None:
    owner = await enrolled_device(env, "Shopping patch owner")
    headers = bearer(owner["access_token"])
    created = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "oranges"},
        headers={**headers, **_idempotency()},
    )
    assert created.status_code == 201, created.text

    for field in ("name", "quantity"):
        response = await env.member.patch(
            f"{API}/shopping/items/{created.json()['id']}",
            json={field: None},
            headers=headers,
        )
        assert response.status_code == 422, response.text


async def test_shopping_undo_rejects_duplicate_active_item(env: Env) -> None:
    owner = await enrolled_device(env, "Shopping undo owner")
    headers = bearer(owner["access_token"])
    original = await env.member.post(
        f"{API}/shopping/items",
        json={"name": "rice", "unit": "kg"},
        headers={**headers, **_idempotency()},
    )
    assert original.status_code == 201, original.text
    purchased = await env.member.post(
        f"{API}/shopping/items/{original.json()['id']}/purchase", headers=headers
    )
    assert purchased.status_code == 200
    replacement = await env.member.post(
        f"{API}/shopping/items",
        json={"name": " RICE ", "unit": "kilogram"},
        headers={**headers, **_idempotency()},
    )
    assert replacement.status_code == 201, replacement.text

    undo = await env.member.post(
        f"{API}/shopping/items/{original.json()['id']}/undo", headers=headers
    )
    assert undo.status_code == 409
    assert undo.json()["error"]["code"] == "shopping_unit_conflict"


async def test_shopping_mutations_cannot_access_another_family_item(env: Env) -> None:
    owner = await enrolled_device(env, "Shopping family scope")
    async with env.app.state.db.sessionmaker() as db:
        family = Family(name="Other shopping family", timezone="UTC")
        db.add(family)
        await db.flush()
        member = User(family_id=family.id, display_name="Other shopper", role="member")
        db.add(member)
        await db.flush()
        item = ShoppingItemRow(
            family_id=family.id,
            created_by=member.id,
            visibility="family",
            name="foreign item",
            normalized_name="foreign item",
            quantity=Decimal("1"),
            unit=None,
            unit_key="each",
            category=None,
            source_capture_id=None,
            status="active",
            idempotency_key=uuid4(),
            request_hash="0" * 64,
        )
        db.add(item)
        await db.flush()
        foreign_item_id = item.id
        await db.commit()

    headers = bearer(owner["access_token"])
    edited = await env.member.patch(
        f"{API}/shopping/items/{foreign_item_id}",
        json={"quantity": "2"},
        headers=headers,
    )
    purchased = await env.member.post(
        f"{API}/shopping/items/{foreign_item_id}/purchase", headers=headers
    )
    removed = await env.member.delete(f"{API}/shopping/items/{foreign_item_id}", headers=headers)
    assert edited.status_code == purchased.status_code == removed.status_code == 404
