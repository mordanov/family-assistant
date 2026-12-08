import json
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, TypeAdapter

from app.api.openapi_export import render_openapi
from app.api.v1.schemas import (
    admin,
    assistant,
    common,
    ideas,
    member,
    notifications,
    recipes,
    shopping,
    tasks,
    trips,
)
from app.api.v1.schemas.common import Page
from app.domains.google import contracts as google_contracts
from app.domains.recipes import contracts as recipe_contracts

CONTRACTS = Path(__file__).resolve().parents[2] / "contracts"
FIXTURES = sorted((CONTRACTS / "fixtures").glob("*.json"))
UNIONS: dict[str, Any] = {
    "ActionResult": assistant.ActionResult,
    "ResolveRequest": assistant.ResolveRequest,
    "ApprovalDecision": admin.ApprovalDecision,
}
MODELS: dict[str, Any] = {
    name: obj
    for module in (
        common,
        member,
        admin,
        assistant,
        ideas,
        trips,
        tasks,
        shopping,
        notifications,
        recipes,
        recipe_contracts,
        google_contracts,
    )
    for name, obj in vars(module).items()
    if isinstance(obj, type) and issubclass(obj, common.ApiModel) and obj is not common.ApiModel
} | UNIONS


def resolve_model(name: str) -> Any:
    if match := re.fullmatch(r"(Page|List)<(\w+)>", name):
        container: Any = Page if match[1] == "Page" else list
        return container[MODELS[match[2]]]
    return MODELS[name]


def fixture_steps() -> list[Any]:
    steps = []
    for path in FIXTURES:
        flow = json.loads(path.read_text())
        for step in flow["steps"]:
            steps.append(pytest.param(step, id=f"{flow['flow']}: {step['name']}"))
    return steps


def test_openapi_snapshot_is_current() -> None:
    expected = render_openapi()
    assert (CONTRACTS / "openapi.json").read_text() == expected, (
        "Contract changed: run `poetry run python -m scripts.export_openapi` and commit."
    )


@pytest.mark.parametrize("step", fixture_steps())
def test_fixture_matches_backend_contract(step: dict[str, Any]) -> None:
    TypeAdapter(resolve_model(step["model"])).validate_python(step["json"])


def test_every_fixture_model_is_published() -> None:
    schemas = json.loads(render_openapi())["components"]["schemas"]
    names = {
        re.sub(r"^(Page|List)<(\w+)>$", r"\2", step["model"])
        for path in FIXTURES
        for step in json.loads(path.read_text())["steps"]
    }
    assert names - UNIONS.keys() <= schemas.keys()


def test_fixture_flows_cover_required_categories() -> None:
    flows = {json.loads(p.read_text())["flow"]: p.read_text() for p in FIXTURES}
    assert {"enrollment", "session", "capture", "chat", "interactions", "status-recovery"} <= set(
        flows
    )
    member_text = "".join(text for name, text in flows.items() if name != "admin")
    for category in ("saved", "already_exists", "done", "answer", "failed"):
        assert f'"type": "{category}"' in member_text, category
    for kind in ("clarification", "choice", "confirmation"):
        assert f'"type": "{kind}"' in member_text, kind
    for resolve in ("answer", "choose", "confirm", "reject"):
        assert f'"type": "{resolve}"' in member_text, resolve


def test_admin_and_member_security_are_disjoint() -> None:
    paths = json.loads(render_openapi())["paths"]
    for path, operations in paths.items():
        for method, operation in operations.items():
            schemes = {name for req in operation.get("security", []) for name in req}
            if path.startswith("/api/v1/admin/"):
                assert "DeviceBearer" not in schemes, (method, path)
                if path != "/api/v1/admin/auth/login":
                    assert "AdminSession" in schemes, (method, path)
            else:
                assert not {"AdminSession", "AdminCsrf"} & schemes, (method, path)
            if path.startswith("/api/v1/admin/") and method != "get" and "AdminSession" in schemes:
                assert "AdminCsrf" in schemes, (method, path)


def test_capture_original_is_not_patchable() -> None:
    with pytest.raises(ValueError):
        assistant.CapturePatch.model_validate({"visibility": "family", "original": {"text": "x"}})
    assert set(assistant.CapturePatch.model_fields) == {"visibility"}


def test_search_request_rejects_blank_query_and_out_of_range_limit() -> None:
    with pytest.raises(ValueError):
        assistant.SearchRequest(q="   ")
    with pytest.raises(ValueError):
        assistant.SearchRequest(q="picnic", limit=101)


def test_search_request_rejects_reversed_date_range() -> None:
    with pytest.raises(ValueError):
        assistant.SearchRequest(
            q="picnic",
            created_after="2026-12-07T00:00:00Z",
            created_before="2026-12-06T00:00:00Z",
        )


def test_every_api_model_forbids_unknown_fields() -> None:
    for name, model in MODELS.items():
        if isinstance(model, type) and issubclass(model, BaseModel):
            assert model.model_config.get("extra") == "forbid", name
