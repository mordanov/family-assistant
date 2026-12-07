# MIV-16 and MIV-18 Family Assistant Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** Deliver private, reliable reminder notifications and an Assistant recipe workflow that saves only through the versioned Family Kitchen contract.

**Architecture:** Keep reminder state, preferences, FCM registrations, and delivery history in the Assistant backend. Reuse its PostgreSQL queue/outbox for leased delivery; keep FCM calls outside database transactions. Treat Kitchen as recipe system of record, use a typed client against committed v1 fixtures, and keep unconfirmed drafts private.

**Tech Stack:** FastAPI, Pydantic, SQLAlchemy/Alembic, PostgreSQL, existing job queue, FCM, Kotlin, Retrofit, Jetpack Compose, Room/WorkManager.

---

## Assumptions and boundaries

- The family-assistant worktree is `.worktrees/miv16-18` on `feat/miv16-18-reminders-recipes`, based on merged `origin/main`.
- New reminder recipient defaults to the family only when the user has not named one; an explicit “Just me” is member-scoped.
- Daily recurrence and weekly recurrence on selected weekdays are the only supported repeat rules. Their local wall-clock behavior across DST follows the design spec.
- FCM and Kitchen credentials are runtime configuration. Tests use fake senders and mock HTTP; no live service or VPS access is needed.
- MIV-18 does not create a second recipe store. It keeps only private drafts and ACL-safe Kitchen references.

## File map

| Files | Responsibility |
| --- | --- |
| `backend/app/api/v1/schemas/notifications.py`, `backend/app/domains/recipes/contracts.py` | Validated reminder/notification and Kitchen request/response shapes. |
| `backend/app/domains/notifications/{models,service,delivery}.py`, `backend/app/api/v1/notifications.py` | Reminder lifecycle, preference and token registration, delivery records, API. |
| `backend/app/domains/recipes/{models,fetch,client,service}.py` | Private recipe drafts, bounded public URL retrieval, Kitchen API client, save lifecycle. |
| `backend/app/domains/capture/{assistant_types,assistant,actions}.py` | Typed reminder/recipe intent extraction and exact owner-bound confirmation. |
| `backend/scripts/capture_jobs.py`, `backend/app/core/config.py`, `backend/alembic/versions/20261207_0011_notifications.py`, `backend/alembic/versions/20261207_0012_recipe_integration.py` | Worker/scheduler wiring, runtime secrets, persistence. |
| `backend/tests/test_notifications.py`, `backend/tests/test_recipe_integration.py`, partner fixtures under `backend/tests/fixtures/partners/` | Backend acceptance, failure, ACL, and contract tests. |
| `android/app/src/main/java/ru/miveralta/assistant/api/AuthApi.kt`, `api/model/`, `ui/`, `AssistantApplication.kt`, `MainActivity.kt`, `app/build.gradle.kts`, localized `res/values*/strings.xml` | Typed Android API, FCM token/deep-link flow, reminder and recipe status UI. |
| `CONTEXT.md`, `state_machines.md`, `data_flow.md`, `backend/scripts/export_openapi.py` | Domain vocabulary, lifecycle/data-flow documentation, OpenAPI snapshot. |

## Tasks

### Task 1: Freeze reminder and partner API contracts

**Files:**
- Create: `backend/app/api/v1/schemas/notifications.py`
- Create: `backend/app/domains/recipes/contracts.py`
- Create: `backend/tests/fixtures/partners/family-kitchen/v1/recipe-create.json`
- Create: `backend/tests/fixtures/partners/family-kitchen/v1/recipe-response.json`
- Create: `backend/tests/fixtures/partners/movie-catalog/v1/safe-add-request.json`
- Create: `backend/tests/fixtures/partners/movie-catalog/v1/safe-add-response.json`
- Create: `backend/tests/test_partner_contracts.py`

- [ ] Define the reminder request/response and action schema before service code:

```python
from datetime import datetime, time
from typing import Literal
from uuid import UUID

from pydantic import Field
from app.api.v1.schemas.common import ApiModel

class ReminderRecurrence(ApiModel):
    frequency: Literal["daily", "weekly"]
    weekdays: list[int] = Field(default_factory=list, max_length=7)

class ReminderView(ApiModel):
    id: UUID
    title: str
    due_at: datetime
    timezone: str
    recipient_type: Literal["family", "member"]
    recipient_member_id: UUID | None
    status: Literal["scheduled", "completed", "dismissed", "cancelled"]

class ReminderCreate(ApiModel):
    title: str = Field(min_length=1, max_length=200)
    due_at: datetime
    timezone: str = Field(min_length=1, max_length=64)
    recipient_type: Literal["family", "member"] = "family"
    recipient_member_id: UUID | None = None
    recurrence: ReminderRecurrence | None = None
    source_capture_id: UUID | None = None

class ReminderAction(ApiModel):
    action: Literal["snooze", "dismiss", "complete"]
    snooze_until: datetime | None = None

class NotificationPreferencePatch(ApiModel):
    push_enabled: bool
    timezone: str = Field(min_length=1, max_length=64)
    quiet_start: time | None = None
    quiet_end: time | None = None
```

- [ ] Add validators: weekly recurrence requires unique weekdays 1–7; daily recurrence has no weekdays; a member recipient requires a member UUID; `due_at` and `snooze_until` are timezone-aware.
- [ ] Define `Ingredient(name: str, quantity: str | None, unit: str | None)`, `KitchenRecipeCreate` with title/description/ingredients/instructions/prep/cook/categories/visibility/source attribution, `KitchenRecipeRef(recipe_id: int, version: int, visibility: Literal["private", "family"], canonical_url: AnyHttpUrl)`, `MovieSafeAddRequest(tmdb_id: int, tmdb_type: Literal["movie", "tv"], category: str, cartoon_subtype: str | None)`, and `MovieSafeAddResult(media_id: UUID, created: bool, canonical_url: AnyHttpUrl)` in `contracts.py`; reuse the existing generic `Page[T]` from `schemas/common.py`. Validate immutable fixture JSON with Pydantic and reject unknown fields.
- [ ] Add boundary tests for invalid timezone, missing member ID for `recipient_type="member"`, malformed partner response, and exact fixture round-trip.
- [ ] Run: `cd backend && poetry run pytest -q tests/test_partner_contracts.py`.
- [ ] Expected: new tests fail until the schemas and fixtures exist, then pass.
- [ ] Commit: `feat: define MIV-16 and MIV-18 API contracts`.

### Task 2: Add reminder persistence and state transitions

**Files:**
- Create: `backend/app/domains/notifications/models.py`
- Create: `backend/alembic/versions/20261207_0011_notifications.py`
- Create: `backend/tests/test_notifications.py`
- Modify: `backend/app/domains/jobs/models.py` only if a new job payload field is required.

- [ ] Add `ReminderRow`, `NotificationPreferenceRow`, `PushRegistrationRow`, and `NotificationDeliveryRow`. Use family/member foreign keys, a unique dedupe key per occurrence/recipient/channel, a UTC due instant, IANA timezone, supported recurrence fields, and explicit lifecycle/delivery statuses.
- [ ] Write migration tests first for uniqueness, cascade/revocation behavior, and round-trip of timezone/recurrence values.
- [ ] Implement service operations with typed signatures:

```python
async def create_reminder(db: AsyncSession, access: ContentAccess, request: ReminderCreate) -> ReminderRow: ...
async def list_reminders(db: AsyncSession, access: ContentAccess, cursor: str | None, limit: int) -> Page[ReminderView]: ...
async def apply_reminder_action(db: AsyncSession, access: ContentAccess, reminder_id: UUID, request: ReminderAction, idempotency_key: UUID) -> ReminderView: ...
```

- [ ] Enforce family default recipient, member ownership, existing temporal parsing, weekly weekday validation, and deterministic DST policy in the service. Reject naive timestamps and unsupported recurrence rather than guessing.
- [ ] Run: `cd backend && poetry run pytest -q tests/test_notifications.py -k 'model or recurrence or action'`.
- [ ] Expected: owner/family access, foreign-family rejection, invalid recurrence, and DST fixtures pass.
- [ ] Commit: `feat: persist scoped reminders and notification state`.

### Task 3: Schedule and deliver notifications through the existing queue

**Files:**
- Create: `backend/app/domains/notifications/delivery.py`
- Modify: `backend/app/domains/jobs/queue.py`
- Modify: `backend/scripts/capture_jobs.py`
- Modify: `backend/app/core/config.py`
- Modify: `backend/tests/test_jobs.py`, `backend/tests/test_notifications.py`

- [ ] Add future `available_at` support to `enqueue` without changing current callers; add a due-reminder scheduling step that inserts deduplicated `reminder.deliver` jobs transactionally.
- [ ] Define a sender protocol and fake sender:

```python
class PushSender(Protocol):
    async def send(self, token: str, notification_id: UUID, title: str) -> PushResult: ...
```

- [ ] Define `PushResult(provider_message_id: str | None)`; a successful return means FCM accepted the send, while provider failures raise typed retryable/permanent exceptions.
- [ ] The worker commits its lease before sending; maps transient FCM errors to bounded queue retry, invalid tokens to registration disablement, missing configuration to a visible terminal state, and permission-denied devices to `suppressed`.
- [ ] Keep notification text generic and deep-link by opaque ID. Persist `sent` only after a successful provider response; use stable collapse keys and document at-least-once delivery.
- [ ] Add tests for two schedulers not creating duplicate occurrences, retry/backoff, expired lease recovery, invalid-token disablement, missing configuration, and provider timeout after acceptance.
- [ ] Run: `cd backend && poetry run pytest -q tests/test_jobs.py tests/test_notifications.py`.
- [ ] Expected: queue tests remain green and every delivery path has an explicit persisted outcome.
- [ ] Commit: `feat: schedule and dispatch reminder notifications`.

### Task 4: Expose notification APIs and assistant reminder actions

**Files:**
- Create: `backend/app/api/v1/notifications.py`
- Modify: `backend/app/main.py`
- Modify: `backend/app/domains/capture/assistant_types.py`
- Modify: `backend/app/domains/capture/assistant.py`
- Modify: `backend/app/domains/capture/actions.py`
- Create: `backend/tests/test_reminder_api.py`

- [ ] Expose authenticated list/create/action, preference/history, and push-registration endpoints. Validate active device enrollment and scope every query by the authenticated family/member.
- [ ] Pin routes as `GET/POST /api/v1/reminders`, `POST /api/v1/reminders/{id}/actions`, `GET /api/v1/notifications`, `PATCH /api/v1/notifications/preferences`, and `PUT /api/v1/notifications/device-token`.
- [ ] Add exact schemas for the `reminder.create` intent and route its execution through the existing confirmation/action boundary; bind confirmation to due time, timezone, recipient, recurrence, and title.
- [ ] Add endpoint tests: a second family cannot list or open reminders; another member cannot operate a private reminder; default recipient is Family; “Just me” is owner-only; replayed actions are idempotent.
- [ ] Run: `cd backend && poetry run pytest -q tests/test_reminder_api.py tests/test_domain_assistant.py tests/test_openai_capture.py`.
- [ ] Expected: new reminder tests pass and existing assistant intent extraction remains compatible.
- [ ] Commit: `feat: expose reminder and notification APIs`.

### Task 5: Implement bounded recipe intake and Kitchen adapter

**Files:**
- Create: `backend/app/domains/recipes/fetch.py`
- Create: `backend/app/domains/recipes/client.py`
- Create: `backend/app/domains/recipes/service.py`
- Create: `backend/app/domains/recipes/models.py`
- Create: `backend/alembic/versions/20261207_0012_recipe_integration.py`
- Modify: `backend/app/domains/capture/assistant_types.py`
- Modify: `backend/app/domains/capture/actions.py`
- Create: `backend/tests/test_recipe_integration.py`

- [ ] Define the Kitchen transport interface before implementation:

```python
class KitchenClient(Protocol):
    async def create_recipe(self, family_id: UUID, member_id: UUID, idempotency_key: UUID, payload: KitchenRecipeCreate) -> KitchenRecipeRef: ...
    async def search_recipes(self, family_id: UUID, member_id: UUID, query: str, cursor: str | None) -> Page[KitchenRecipeRef]: ...
```

- [ ] Add a `RecipeDraftRow` migration for owner, source capture/URL, normalized draft JSON, private visibility, state, partner recipe ID/version, and idempotency key. Add tests first for public-URL-only fetch, redirect-to-private rejection, response-size/time limits, extraction with missing fields, duplicate save retry, and unavailable Kitchen draft retention.
- [ ] Implement redirect-by-redirect DNS/IP validation; prohibit credentials in URLs and arbitrary file types. Persist only a private Assistant draft until exact confirmation.
- [ ] Bind the idempotency key to the confirmed action snapshot. Send the v1 headers and payload, persist returned recipe ID/version/URL, and report `Not saved` on configuration, network, authorization, or version conflict.
- [ ] Run: `cd backend && poetry run pytest -q tests/test_recipe_integration.py tests/test_domain_assistant.py`.
- [ ] Expected: no network call occurs during tests; all partner behavior uses fixtures or a mock transport.
- [ ] Commit: `feat: add confirmed Family Kitchen recipe workflow`.

### Task 6: Add Android reminder and recipe experiences

**Files:**
- Modify: `android/app/src/main/java/ru/miveralta/assistant/api/AuthApi.kt`
- Create/modify: `android/app/src/main/java/ru/miveralta/assistant/api/model/Notifications.kt`
- Create/modify: `android/app/src/main/java/ru/miveralta/assistant/api/model/Recipes.kt`
- Create/modify: `android/app/src/main/java/ru/miveralta/assistant/ui/NotificationsScreen.kt`
- Create/modify: `android/app/src/main/java/ru/miveralta/assistant/ui/RecipeStatusCard.kt`
- Modify: `android/app/src/main/java/ru/miveralta/assistant/MainActivity.kt`
- Modify: `android/app/src/main/java/ru/miveralta/assistant/AssistantApplication.kt`
- Modify: `android/app/build.gradle.kts`, Android manifest, and English/Russian strings.

- [ ] Add serialization models and Retrofit methods first; compile `:app:compileDebugKotlin` before wiring UI.
- [ ] Add notification permission handling, FCM registration with active enrollment credentials, generic notification text, authenticated deep-link loading, and idempotent snooze/dismiss/complete calls.
- [ ] Add preference/history UI and recipe draft/confirmation/save/retry/search/edit status. A denied permission leaves capture and chat usable.
- [ ] Unit-test serialization, reminder action state, permission-denied state, deep-link routing, and account/enrollment isolation.
- [ ] Run: `JAVA_HOME=/tmp/family-assistant-jdk17/Contents/Home ANDROID_HOME=/opt/homebrew/share/android-commandlinetools ANDROID_SDK_ROOT=/opt/homebrew/share/android-commandlinetools PATH=/tmp/family-assistant-jdk17/Contents/Home/bin:$PATH /tmp/family-assistant-gradle-8.4/gradle-8.4/bin/gradle -p android :app:testDebugUnitTest :app:assembleDebug`.
- [ ] Expected: unit tests pass and a debug APK assembles with no committed Firebase credentials.
- [ ] Commit: `feat: add Android reminder and recipe flows`.

### Task 7: Update contracts, project context, and verify the PR

**Files:**
- Modify: `backend/scripts/export_openapi.py` and the checked-in OpenAPI snapshot.
- Modify: `CONTEXT.md`, `state_machines.md`, `data_flow.md`.
- Modify: `backend/tests/test_contracts.py` and focused feature tests.

- [ ] Regenerate OpenAPI; verify Android API models and partner fixtures match the versioned contracts.
- [ ] Document reminder delivery states, recipe draft/confirmation states, and data movement without storing credentials or personal content.
- [ ] Run:

```bash
cd backend
poetry run ruff check .
poetry run ruff format --check .
poetry run mypy app tests scripts
MIVERALTA_TEST_DATABASE_URL='postgresql+asyncpg://assistant:assistant@localhost:55433/assistant_test?ssl=disable' poetry run pytest -q
```

- [ ] Run the Android command from Task 6, `git diff --check`, and review the exact branch diff. Do not deploy or merge.
- [ ] Expected: Ruff/mypy clean, full backend tests pass, Android unit tests/build pass, and all four acceptance criteria in the design spec have focused tests.
- [ ] Commit: `test: verify MIV-16 and MIV-18 integration`.

