# MIV-17 Family Kitchen Recipe Contract Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** Add a versioned Family Kitchen service contract for family/member-scoped recipe access without changing the legacy shared catalog.

**Architecture:** Add explicit Assistant-family/member-to-Kitchen-user mappings and scope the integration API at its read/write boundary. Apply the same visibility predicate to search, menu projections, indexes, and assets; serve scoped files only through authorized routes.

**Tech Stack:** FastAPI, Pydantic, SQLAlchemy/Alembic, Meilisearch, React, Vitest.

---

## Assumptions and boundaries

- Work in `../web-projects/family-kitchen-recipes/.worktrees/miv17` on `feat/miv17-kitchen-contract`.
- MIV-17 is the only ticket in this repository PR. The Assistant consumes the matching fixture from its own feature branch; no live Assistant credentials are required.
- Legacy recipes stay shared as they are today. No recipe is auto-imported into an Assistant family.
- Missing service credentials or explicit mappings fail closed; username/display-name matching is prohibited.

## File map

| Files | Responsibility |
| --- | --- |
| `backend/app/integrations/miveralta/{auth,schemas,recipes}.py` | Versioned service auth, explicit scope, validation, and recipe operations. |
| `backend/app/models.py`, `backend/alembic/versions/0021_miveralta_recipe_scope.py` | Family/member mapping, recipe owner/visibility/version, request idempotency. |
| `backend/app/api/recipes.py`, `backend/app/api/menus.py`, `backend/app/main.py` | Preserve legacy routes; enforce scoped derived reads and protect scoped assets. |
| `backend/app/services/search.py`, `backend/scripts/provision_assistant_member.py` | ACL-aware search indexing and explicit mapping provisioning. |
| `backend/tests/test_scoped_recipes.py`, `backend/tests/test_recipe_assets.py`, existing `backend/tests/test_recipes.py` | Contract, ACL, idempotency, derived-read, and regression tests. |
| `frontend/src/pages/recipes/RecipeFormModal.jsx`, `RecipeCard.jsx`, `RecipeDetailModal.jsx`, `frontend/src/api.js`, `frontend/tests/recipes.test.js` | Visibility display/edit affordance and owner-safe UI behavior. |

## Tasks

### Task 1: Define the v1 integration contract

**Files:**
- Create: `backend/app/integrations/miveralta/schemas.py`
- Create: `backend/tests/test_miveralta_contract.py`
- Modify: `backend/app/main.py`

- [ ] Define the route and schema boundary before adding persistence:

```python
from typing import Literal
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, Field

class RecipeScope(BaseModel):
    family_id: UUID
    member_id: UUID

class Ingredient(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    quantity: str | None = Field(default=None, max_length=80)
    unit: str | None = Field(default=None, max_length=40)

class RecipeCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2_000)
    ingredients: list[Ingredient] = Field(min_length=1, max_length=100)
    instructions: list[str] = Field(min_length=1, max_length=100)
    prep_minutes: int | None = Field(default=None, ge=0, le=1_440)
    cook_minutes: int | None = Field(default=None, ge=0, le=1_440)
    categories: list[str] = Field(default_factory=list)
    visibility: Literal["private", "family"]
    source_url: AnyHttpUrl | None = None
    attribution: str | None = None
```

- [ ] Use service `Authorization: Bearer <token>`, `X-Miveralta-Family-ID: <uuid>`, `X-Miveralta-Member-ID: <uuid>`, `Idempotency-Key: <uuid>` for create, and `If-Match: <version>` for edits/deletes. Implement the five paths pinned in the design spec.
- [ ] Add response schemas for `recipe_id`, `version`, `visibility`, and `canonical_url`; reject extra/unbounded input and missing/invalid scope.
- [ ] Add tests that assert OpenAPI path/method shapes and that same-key payload mismatch yields conflict.
- [ ] Run: `cd backend && .venv/bin/python -m pytest -q tests/test_miveralta_contract.py`.
- [ ] Expected: schema tests pass without any database write.
- [ ] Commit: `feat: define scoped recipe integration contract`.

### Task 2: Add explicit mapping and recipe ownership persistence

**Files:**
- Modify: `backend/app/models.py`
- Create: `backend/alembic/versions/0021_miveralta_recipe_scope.py`
- Create: `backend/scripts/provision_assistant_member.py`
- Create: `backend/tests/test_miveralta_migration.py`

- [ ] Add mapping rows keyed by Assistant family UUID/member UUID and linked to an existing Kitchen `User.id`; add unique constraints so one Assistant member cannot map ambiguously.
- [ ] Add nullable owner/scope/version fields on recipes so existing rows retain legacy shared behavior. Add idempotency records keyed by caller and idempotency key with request hash and recipe result.
- [ ] Write migration tests before the migration implementation: upgrade preserves existing recipe rows as legacy-shared, new mappings are unique, and downgrade is safe for empty integration data.
- [ ] Implement the migration and an explicit management command that requires the Assistant UUIDs and Kitchen user ID; never look users up by username.
- [ ] Run: `cd backend && .venv/bin/python -m alembic upgrade head && .venv/bin/python -m pytest -q tests/test_miveralta_migration.py`.
- [ ] Expected: existing recipe count and visibility remain unchanged.
- [ ] Commit: `feat: persist explicit Assistant recipe mappings`.

### Task 3: Implement service authentication and scoped CRUD

**Files:**
- Create: `backend/app/integrations/miveralta/auth.py`
- Create: `backend/app/integrations/miveralta/recipes.py`
- Modify: `backend/app/config.py`
- Modify: `backend/app/main.py`
- Create: `backend/tests/test_scoped_recipes.py`

- [ ] Add a dedicated service secret setting and constant-time bearer comparison. Resolve family/member IDs only through the explicit mapping table.
- [ ] Implement authorization predicates: private reads require mapped owner; family reads require a mapped member of that family; edit/delete require owner or existing Kitchen admin policy. Return 404 for inaccessible IDs.
- [ ] Implement `POST`, cursor-paginated `GET/search`, `GET/{recipe_id}`, `PATCH/{recipe_id}`, and `DELETE/{recipe_id}`. Create stores a request hash; same key/same hash returns the original ID, different hash returns 409. Updates/deletes compare `If-Match` against the stored version.
- [ ] Add contract tests for unauthenticated, unmapped, foreign-family, same-family non-owner/private, owner, family-visible, idempotent retry, conflicting key, stale version, and deletion cases.
- [ ] Run: `cd backend && .venv/bin/python -m pytest -q tests/test_scoped_recipes.py tests/test_miveralta_contract.py`.
- [ ] Expected: every new route has positive and negative authorization cases.
- [ ] Commit: `feat: enforce scoped recipe API access`.

### Task 4: Apply authorization to all direct and derived reads

**Files:**
- Modify: `backend/app/api/recipes.py`
- Modify: `backend/app/api/menus.py`
- Modify: `backend/app/services/search.py`
- Modify: `backend/app/main.py`
- Create: `backend/tests/test_recipe_assets.py`

- [ ] Add `family_id`, `owner_member_id`, and `legacy_shared` metadata to Meilisearch documents. Filter by ACL before ranking/limit and recheck IDs in SQL before building response fields, counts, or snippets.
- [ ] Scope menu planning, recommendations, exports, and every query that materializes a `MenuItem.recipe`; keep legacy rows readable through the current routes.
- [ ] Move new scoped uploads outside `/uploads` and `/documents` static roots. Add authenticated asset handlers that resolve recipe→asset and reapply the same visibility predicate; keep old legacy asset URLs working.
- [ ] Write tests that attempt private recipe access through direct ID, search, menu, image, and PDF paths as owner, same-family peer, and foreign-family member. Also test visibility change and delete invalidation.
- [ ] Run: `cd backend && .venv/bin/python -m pytest -q tests/test_recipe_assets.py tests/test_scoped_recipes.py tests/test_recipes.py tests/test_menus.py`.
- [ ] Expected: private data, metadata, search hits, and asset bytes are absent for unauthorized callers; legacy recipe tests remain green.
- [ ] Commit: `fix: enforce recipe visibility on derived reads`.

### Task 5: Make scoped visibility understandable in Kitchen UI

**Files:**
- Modify: `frontend/src/pages/recipes/RecipeFormModal.jsx`
- Modify: `frontend/src/pages/recipes/RecipeCard.jsx`
- Modify: `frontend/src/pages/recipes/RecipeDetailModal.jsx`
- Modify: `frontend/src/api.js`
- Modify: `frontend/tests/recipes.test.js`

- [ ] Show an explicit `Private` or `Family` visibility choice for scoped integration recipes and a visible owner label; do not make a legacy recipe private merely by opening/editing it.
- [ ] Hide edit/delete actions from non-owners unless the server explicitly returns owner/admin capability. Keep direct API authorization authoritative.
- [ ] Add UI tests for visibility label/choice, no edit action for non-owner, and legacy shared recipe rendering.
- [ ] Run: `cd frontend && npm test && npm run build`.
- [ ] Expected: accessibility labels identify visibility and all existing recipe/menu tests pass.
- [ ] Commit: `feat: show scoped recipe ownership in Kitchen`.

### Task 6: Verify contract, migrations, and compatibility

**Files:**
- Modify: `README.md` and the generated FastAPI OpenAPI schema if the repository checks in one.
- Review: all files in Tasks 1–5.

- [ ] Run: `cd backend && .venv/bin/python -m pytest -q && .venv/bin/python -m alembic upgrade head`.
- [ ] Run: `cd frontend && npm test && npm run build`; run backend formatting/lint commands already defined by repository CI.
- [ ] Verify `git diff --check`, legacy recipe/menu tests, migration preservation, and that direct static paths do not point to new scoped assets.
- [ ] Expected: backend and frontend baselines plus new authorization tests pass; no real recipe content or credentials appear in fixtures.
- [ ] Commit: `test: verify MIV-17 scoped recipe contract`.

