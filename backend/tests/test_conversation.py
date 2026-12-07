import asyncio
from uuid import uuid4

from tests.test_captures import PAYLOAD
from tests.test_identity import API, Env, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401


async def test_conversation_catchup_is_ordered_idempotent_and_private(env: Env) -> None:
    member = bearer((await enrolled_device(env, "Conversation owner"))["access_token"])
    peer = bearer((await enrolled_device(env, "Conversation peer"))["access_token"])

    async def send(note: str, key: str) -> dict[str, str]:
        response = await env.member.post(
            f"{API}/captures",
            headers={**member, "Idempotency-Key": key},
            json={**PAYLOAD, "text": note},
        )
        assert response.status_code in {200, 202}
        result: dict[str, str] = response.json()
        return result

    key = str(uuid4())
    first, replay = await asyncio.gather(
        send("First private turn", key), send("First private turn", key)
    )
    await send("Second private turn", str(uuid4()))
    assert first["id"] == replay["id"]
    conversation = (await env.member.get(f"{API}/conversations/current", headers=member)).json()
    url = f"{API}/conversations/{conversation['id']}/messages"
    response = await env.member.get(url, headers=member, params={"after_seq": 0})
    assert response.status_code == 200
    turns = response.json()["items"]
    assert [(item["seq"], item["text"]) for item in turns] == [
        (1, "First private turn"),
        (2, "Second private turn"),
    ]
    assert conversation["last_seq"] == turns[-1]["seq"]
    assert (await env.member.get(url, headers=peer)).status_code == 404
    newest = (await env.member.get(url, headers=member, params={"limit": 1})).json()
    older = (
        await env.member.get(url, headers=member, params={"cursor": newest["next_cursor"]})
    ).json()
    assert [item["seq"] for item in newest["items"] + older["items"]] == [2, 1]
