import json
from datetime import time
from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

from app.api.v1.schemas.notifications import NotificationPreferencePatch, ReminderCreate
from app.domains.movies.contracts import MovieSafeAddRequest, MovieSafeAddResult
from app.domains.recipes.contracts import (
    KitchenRecipeRef,
    KitchenRecipeWireRecipe,
)

FIXTURES = Path(__file__).parent / "fixtures" / "partners"


def _fixture(path: str) -> dict[str, object]:
    return cast(dict[str, object], json.loads((FIXTURES / path).read_text()))


def test_reminder_contract_rejects_invalid_timezone_and_member_without_id() -> None:
    with pytest.raises(ValidationError):
        NotificationPreferencePatch(push_enabled=True, timezone="Mars/Olympus")

    with pytest.raises(ValidationError):
        ReminderCreate(
            title="Take medication",
            due_at="2026-12-08T09:00:00+01:00",
            timezone="Europe/Madrid",
            recipient_type="member",
        )


def test_notification_preferences_reject_empty_quiet_hour_interval() -> None:
    with pytest.raises(ValidationError):
        NotificationPreferencePatch(
            push_enabled=True,
            timezone="Europe/Madrid",
            quiet_start=time(22, 0),
            quiet_end=time(22, 0),
        )


def test_partner_fixtures_round_trip_through_strict_contracts() -> None:
    create = KitchenRecipeWireRecipe.model_validate(
        _fixture("family-kitchen/v1/recipe-create.json")
    )
    assert KitchenRecipeWireRecipe.model_validate_json(create.model_dump_json()) == create
    result = KitchenRecipeRef.model_validate(_fixture("family-kitchen/v1/recipe-response.json"))
    assert KitchenRecipeRef.model_validate_json(result.model_dump_json()) == result

    movie_request = MovieSafeAddRequest.model_validate(
        _fixture("movie-catalog/v1/safe-add-request.json")
    )
    assert MovieSafeAddRequest.model_validate_json(movie_request.model_dump_json()) == movie_request
    movie_result = MovieSafeAddResult.model_validate(
        _fixture("movie-catalog/v1/safe-add-response.json")
    )
    assert MovieSafeAddResult.model_validate_json(movie_result.model_dump_json()) == movie_result


def test_partner_contract_rejects_malformed_response_and_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        KitchenRecipeRef.model_validate({"recipe_id": "not-an-integer"})

    with pytest.raises(ValidationError):
        MovieSafeAddRequest.model_validate(
            {
                "tmdb_id": 42,
                "tmdb_type": "movie",
                "category": "film",
                "untrusted_title": "must not be accepted",
            }
        )


def test_movie_contract_uses_catalog_category_values() -> None:
    with pytest.raises(ValidationError):
        MovieSafeAddRequest(tmdb_id=550, tmdb_type="movie", category="film")

    request = MovieSafeAddRequest(
        tmdb_id=550,
        tmdb_type="movie",
        category="family_movie",
    )
    assert request.category == "family_movie"
