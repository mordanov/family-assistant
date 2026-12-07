# MIV-19 Movie Catalog Safe-Add Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** Add a service-authenticated, atomic Movie Catalog get-or-create contract keyed by TMDB type/ID and return a canonical link that survives login.

**Architecture:** Normalize TMDB identity into a unique provider-identity table. Serialize resolution per identity, reconcile exactly one legacy match, and return a conflict for ambiguous duplicates. Route existing web/bot confirmation through the same service; keep user auth separate from the integration credential.

**Tech Stack:** FastAPI, Pydantic, SQLAlchemy/Alembic, PostgreSQL, React, React Router, Vitest.

---

## Assumptions and boundaries

- Work in `../movie-catalog/.worktrees/miv19` on `feat/miv19-movie-safe-add`.
- MIV-19 includes the Movie Catalog contract and authenticated deep link only; Assistant TMDB search/conversation (MIV-20) is out of scope.
- The catalog server fetches authoritative metadata with its own TMDB credentials. Tests mock TMDB and use the local PostgreSQL test DB on port 5434.
- Inventory duplicate legacy TMDB identities read-only before enabling the uniqueness migration. Never merge/delete legacy rows automatically.

## File map

| Files | Responsibility |
| --- | --- |
| `backend/app/schemas.py`, `backend/app/config.py` | Safe-add request/result types and service credential. |
| `backend/app/models.py`, `backend/alembic/versions/003_tmdb_safe_add.py` | Provider identity, idempotency, Assistant origin/actor metadata. |
| `backend/app/services/media_identity.py`, `backend/app/routers/integration_router.py` | Atomic get-or-create and service-authenticated route. |
| `backend/app/routers/resolve_router.py`, `backend/app/routers/media_router.py` | Route existing confirmation and TMDB-bearing creates through shared identity logic. |
| `backend/scripts/report_tmdb_duplicates.py`, `backend/tests/test_media.py`, `backend/tests/test_resolve.py`, `backend/tests/test_safe_add.py` | Read-only inventory and DB/API behavior. |
| `web/src/App.tsx`, `web/src/pages/Catalog.tsx`, `web/src/pages/Login.tsx`, `web/src/api.ts`, `web/src/api.test.ts` | Protected canonical route and safe post-login return path. |

## Tasks

### Task 1: Define service contract and authenticated deep-link shape

**Files:**
- Modify: `backend/app/schemas.py`
- Modify: `backend/app/config.py`
- Create: `backend/tests/test_safe_add.py`
- Modify: `web/src/api.test.ts`

- [ ] Define the route contracts before adding database behavior:

```python
from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, Field

class SafeAddRequest(BaseModel):
    tmdb_id: int = Field(gt=0)
    tmdb_type: Literal["movie", "tv"]
    category: MediaCategory
    cartoon_subtype: CartoonSubtype | None = None

class SafeAddResponse(BaseModel):
    media_id: UUID
    created: bool
    canonical_url: AnyHttpUrl
```

- [ ] Pin `GET /api/integrations/miveralta/v1/media/tmdb/{tmdb_type}/{tmdb_id}` and `POST /api/integrations/miveralta/v1/media`; POST requires `Idempotency-Key`, both require the dedicated service bearer token, and both accept optional `X-Miveralta-Member-ID` audit metadata.
- [ ] Define the browser contract as `/media/{media_id}`. Add tests that reject external `next` values and preserve a safe internal media path.
- [ ] Run: `cd backend && .venv/bin/python -m pytest -q tests/test_safe_add.py` and `cd web && npm test`.
- [ ] Expected: the new route/auth and deep-link tests fail until implemented; existing API tests remain unchanged.
- [ ] Commit: `feat: define Movie Catalog safe-add contract`.

### Task 2: Inventory legacy identities and add normalized identity storage

**Files:**
- Create: `backend/scripts/report_tmdb_duplicates.py`
- Modify: `backend/app/models.py`
- Create: `backend/alembic/versions/003_tmdb_safe_add.py`
- Create: `backend/tests/test_safe_add_migration.py`

- [ ] Implement the inventory script as a read-only query grouping existing JSONB `external_ids.tmdb` by normalized TMDB type and ID; print only counts and duplicate keys, never title/personal notes.
- [ ] Run the script against a disposable test DB and keep production execution out of scope.
- [ ] Add `MediaProviderIdentity(provider, media_type, external_id, media_id)` with unique identity constraint, plus unique `(service, idempotency_key)` request rows and a stored request hash. Add Assistant origin and optional initiating-member metadata without changing existing `source` meanings.
- [ ] Write migration tests first: empty upgrade creates constraints; an existing single match can be mapped; duplicate legacy rows remain untouched and cause integration conflict.
- [ ] Run: `cd backend && DATABASE_URL='postgresql+asyncpg://catalog:changeme@127.0.0.1:5434/moviecatalog_test' .venv/bin/python -m pytest -q tests/test_safe_add_migration.py`.
- [ ] Expected: migration preserves all media rows and enforces uniqueness only in the normalized identity table.
- [ ] Commit: `feat: persist normalized TMDB identities`.

### Task 3: Implement atomic identity reconciliation

**Files:**
- Create: `backend/app/services/media_identity.py`
- Modify: `backend/app/routers/resolve_router.py`
- Modify: `backend/app/routers/media_router.py`
- Create: `backend/tests/test_safe_add.py`

- [ ] Implement `get_or_create_tmdb_media(db, tmdb_type, tmdb_id, metadata, idempotency_key, actor_id)` with a PostgreSQL advisory lock per normalized identity.
- [ ] Under the lock, query normalized identity first, then legacy JSONB rows: return one legacy match and backfill the mapping; return 409 for multiple matches; create media plus identity in one transaction for zero matches.
- [ ] On an idempotency-key hit return the stored result for the same request hash and reject a different hash. Let the database uniqueness constraint remain the final race guard.
- [ ] Route existing `/api/media/confirm` through the same service while retaining its current TMDB language fallback and category/type mapping. Preserve existing web and bot fields.
- [ ] When `POST /api/media` carries a TMDB external ID, use the same normalized identity guard; keep manual records without TMDB IDs on the existing path.
- [ ] Add tests for movie/TV collision separation, one legacy match reuse, duplicate conflict with no new insert, two concurrent same-ID calls, retry after response loss, and normal web confirmation compatibility.
- [ ] Run: `cd backend && DATABASE_URL='postgresql+asyncpg://catalog:changeme@127.0.0.1:5434/moviecatalog_test' .venv/bin/python -m pytest -q tests/test_safe_add.py tests/test_resolve.py tests/test_media.py`.
- [ ] Expected: concurrent calls yield one media ID; no duplicate row is created.
- [ ] Commit: `feat: make TMDB add atomic and idempotent`.

### Task 4: Add service authentication and safe-add endpoints

**Files:**
- Create: `backend/app/routers/integration_router.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/config.py`
- Modify: `backend/tests/test_safe_add.py`

- [ ] Add the dedicated service secret as required configuration for the integration routes only. Compare bearer credentials in constant time; do not accept user JWTs or log credentials.
- [ ] GET returns an existing identity, 404 when absent, and 409 for ambiguous legacy records. POST gets trusted metadata from the existing TMDB service, then invokes `get_or_create_tmdb_media`.
- [ ] Return `media_id`, `created`, and `https://movies.miveralta.ru/media/{media_id}`. Missing TMDB/service configuration and provider failures return explicit non-success errors.
- [ ] Test absent/invalid service token, wrong identity type, TMDB failure, idempotent repeat, and duplicate legacy conflict.
- [ ] Run: `cd backend && DATABASE_URL='postgresql+asyncpg://catalog:changeme@127.0.0.1:5434/moviecatalog_test' .venv/bin/python -m pytest -q tests/test_safe_add.py`.
- [ ] Expected: no endpoint claims success without a persisted media ID.
- [ ] Commit: `feat: expose authenticated safe-add API`.

### Task 5: Preserve canonical media link through login

**Files:**
- Modify: `web/src/App.tsx`
- Modify: `web/src/pages/Catalog.tsx`
- Modify: `web/src/pages/Login.tsx`
- Modify: `web/src/api.ts`
- Modify: `web/src/api.test.ts`
- Create: `web/src/pages/deepLink.test.tsx`

- [ ] Add protected `/media/:mediaId` route that fetches that exact record and opens its detail view; unknown UUIDs render the normal not-found state.
- [ ] Change protected-route redirect to preserve `pathname + search + hash` as an internal `next` path. After successful login, validate it remains same-origin and navigate to it; otherwise navigate to `/`.
- [ ] Add tests for direct authenticated open, unauthenticated redirect and return, malformed ID, missing record, and external `next` rejection.
- [ ] Run: `cd web && npm test && npm run build && npm run lint`.
- [ ] Expected: all tests pass, direct media links restore the intended detail view, and `tsc`/Vite build succeed.
- [ ] Commit: `feat: restore authenticated Movie Catalog deep links`.

### Task 6: Verify duplicate safety and PR readiness

**Files:**
- Review: all files from Tasks 1–5.
- Modify: `README.md` only to document service configuration and endpoint behavior.

- [ ] Run:

```bash
cd backend
DATABASE_URL='postgresql+asyncpg://catalog:changeme@127.0.0.1:5434/moviecatalog_test' .venv/bin/python -m pytest -q
cd ../web
npm test
npm run build
npm run lint
```

- [ ] Run `git diff --check`; confirm duplicate inventory is read-only and no real credential appears in source, tests, or logs.
- [ ] Verify the safe-add endpoint and existing web/bot flows share the same identity service. Do not merge or deploy.
- [ ] Commit: `test: verify MIV-19 safe-add and deep links`.

