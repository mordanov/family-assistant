from uuid import UUID, uuid4

from app.domains.movies.contracts import MovieSafeAddRequest, MovieSafeAddResult, TMDBCandidate
from tests.test_identity import API, Env, bearer, enrolled_device
from tests.test_identity import env as env  # noqa: F401


class TMDBFixture:
    async def search(self, query: str, language: str = "ru-RU") -> list[TMDBCandidate]:
        assert query == "Dune"
        return [
            TMDBCandidate(
                tmdb_id=42,
                tmdb_type="movie",
                title="Dune",
                year=2021,
            )
        ]

    async def details(self, tmdb_type: str, tmdb_id: int) -> TMDBCandidate:
        assert (tmdb_type, tmdb_id) == ("movie", 42)
        return TMDBCandidate(
            tmdb_id=tmdb_id,
            tmdb_type=tmdb_type,
            title="Dune",
            year=2021,
        )


class MovieCatalogFixture:
    def __init__(self) -> None:
        self.add_count = 0
        self.media_id = UUID("018f3f53-c8f4-7a41-a24c-fde4c8dd10f7")

    async def lookup(self, tmdb_type: str, tmdb_id: int) -> MovieSafeAddResult | None:
        if self.add_count:
            return MovieSafeAddResult(
                media_id=self.media_id,
                created=False,
                canonical_url=f"https://movies.example.test/media/{self.media_id}",
            )
        return None

    async def safe_add(
        self, payload: MovieSafeAddRequest, idempotency_key: str, member_id: str
    ) -> MovieSafeAddResult:
        assert payload.tmdb_id == 42
        assert payload.tmdb_type == "movie"
        assert idempotency_key
        assert member_id
        self.add_count += 1
        return MovieSafeAddResult(
            media_id=self.media_id,
            created=True,
            canonical_url=f"https://movies.example.test/media/{self.media_id}",
        )


async def test_movie_confirmation_is_owner_bound_exact_and_idempotent(env: Env) -> None:
    owner_session = await enrolled_device(env, "Movie owner")
    peer_session = await enrolled_device(env, "Movie peer")
    catalog = MovieCatalogFixture()
    env.app.state.tmdb_client = TMDBFixture()
    env.app.state.movie_catalog_client = catalog
    owner_headers = bearer(owner_session["access_token"])
    peer_headers = bearer(peer_session["access_token"])

    search = await env.member.get(
        f"{API}/movies/search",
        params={"q": "Dune"},
        headers=owner_headers,
    )
    assert search.status_code == 200, search.text
    assert search.json()[0]["candidate"]["tmdb_id"] == 42

    stage_key = uuid4()
    staged = await env.member.post(
        f"{API}/movies/confirmations",
        json={"tmdb_id": 42, "tmdb_type": "movie", "category": "family_movie"},
        headers={**owner_headers, "Idempotency-Key": str(stage_key)},
    )
    assert staged.status_code == 201, staged.text
    confirmation = staged.json()
    assert confirmation["tmdb_id"] == 42
    assert confirmation["tmdb_type"] == "movie"
    assert "candidate" not in confirmation
    confirmation_id = confirmation["id"]

    denied = await env.member.post(
        f"{API}/movies/confirmations/{confirmation_id}/resolve",
        json={"action_digest": confirmation["action_digest"]},
        headers={**peer_headers, "Idempotency-Key": str(uuid4())},
    )
    assert denied.status_code == 404
    assert catalog.add_count == 0

    wrong_digest = await env.member.post(
        f"{API}/movies/confirmations/{confirmation_id}/resolve",
        json={"action_digest": "0" * 64},
        headers={**owner_headers, "Idempotency-Key": str(uuid4())},
    )
    assert wrong_digest.status_code == 409
    assert catalog.add_count == 0

    confirm_key = uuid4()
    confirmed = await env.member.post(
        f"{API}/movies/confirmations/{confirmation_id}/resolve",
        json={"action_digest": confirmation["action_digest"]},
        headers={**owner_headers, "Idempotency-Key": str(confirm_key)},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "succeeded"
    assert confirmed.json()["result"]["media_id"] == str(catalog.media_id)

    replay = await env.member.post(
        f"{API}/movies/confirmations/{confirmation_id}/resolve",
        json={"action_digest": confirmation["action_digest"]},
        headers={**owner_headers, "Idempotency-Key": str(confirm_key)},
    )
    assert replay.status_code == 200
    assert replay.json() == confirmed.json()
    assert catalog.add_count == 1
