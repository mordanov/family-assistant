# Miveralta Search and Daily Chat Implementation Plan

> **For agentic workers:** Follow the accepted project request. Implement MIV-11 and MIV-12 in one PR, using the merged MIV-10 in `main` as baseline. Use TDD and existing contract, ACL, migration and Compose patterns.

**Goal:** Deliver private, citation-grounded capture search and make the Android app a usable daily chat client with history, search, voice and inline interactions.

**Architecture:** Keep authorization and ranking in a member-scoped FastAPI domain service. Use PostgreSQL full-text ranking by default and optional versioned pgvector retrieval when the separately configured embedding path is enabled. Keep Android's durable offline capture queue; add conversation/search repositories and a Compose chat surface above the existing APIs.

**Tech Stack:** Python 3.13, FastAPI, SQLAlchemy async, PostgreSQL/pgvector, Alembic, Kotlin, Jetpack Compose, Retrofit, Room, WorkManager.

---

## File map and implementation boundaries

- `backend/app/api/v1/schemas/assistant.py`, `member.py`: typed paginated search request/response and one member-only endpoint.
- `backend/app/domains/knowledge/{models,search,embeddings}.py`: versioned derived capture index, scoped hybrid retrieval and embedding job.
- `backend/app/core/config.py`, `backend/app/infrastructure/openai_capture.py`, `backend/scripts/capture_jobs.py`: explicit optional embedding configuration and retryable indexing.
- `backend/alembic/versions/0008_knowledge_search.py`: additive pgvector/index schema; capture changes enqueue re-indexing and visibility changes remove stale derived data.
- `backend/tests/test_search.py`, `test_contracts.py`, `test_captures.py`: access, ranking, provenance, deletion and API fixtures.
- `android/app/src/main/java/ru/miveralta/assistant/api/{AuthApi,model/Assistant.kt}`: typed messages/interactions/search API models and Retrofit calls.
- `android/app/src/main/java/ru/miveralta/assistant/{AppViewModel.kt,conversation/ConversationRepository.kt}`: restore/catch-up, search and interaction submissions.
- `android/app/src/main/java/ru/miveralta/assistant/ui/{HomeScreen,ChatScreen,SearchScreen,CaptureScreen}.kt`: chat-first navigation and source-linked search.
- `android/app/src/main/res/values*/strings.xml`, Android tests: bilingual navigation, accessible labels and failure/empty states.
- `docs/miveralta_assistant_specification_v1.3.md`, `deploy/README.md`, `contracts/openapi.json`, fixtures: requirements, opt-in operations, and wire contract.

## Task 1: Freeze API and index contracts

**Files:** `backend/app/api/v1/schemas/assistant.py`, `backend/app/domains/knowledge/models.py`, `backend/tests/test_contracts.py`, `android/app/src/main/java/ru/miveralta/assistant/api/model/Assistant.kt`

- [x] Define `SearchHit` with `capture_id`, `title`, `snippet`, `score`, `created_at`, and `RecordRef`; define `SearchRequest` as `q`, optional date/status filters, and `limit`; use `Page[SearchHit]`.
- [x] Add matching Kotlin wire types with strict serialization and a search-hit fixture.
- [x] Run OpenAPI export and contract checks after Task 3 adds the route that publishes these models.

## Task 2: Prove scoped lexical search

**Files:** `backend/tests/test_search.py`, `backend/app/domains/knowledge/search.py`

- [x] Add an API test creating one owner-private and one family-visible capture, then search as the owner and a second member. Assert the second member receives the shared hit only, and the inaccessible ID and text are absent.
- [x] Add an empty-query validation test and a phrase-ranking fixture using synthetic capture text.
- [x] Run `cd backend && poetry run pytest -q tests/test_search.py`; confirm red because `/search` is not implemented.
- [x] Implement the minimum SQL full-text query with `ContentAccess.visible(...)` applied before ranking, result limiting, snippet construction and `RecordRef` creation. Return no model-generated summary.
- [x] Re-run the focused tests; expected: authorized citations only and relevant lexical hits.

## Task 3: Add the member search route and filters

**Files:** `backend/app/api/v1/member.py`, `backend/app/api/v1/schemas/assistant.py`, `backend/tests/test_search.py`, `contracts/openapi.json`

- [x] Add `GET /api/v1/search?q=...&created_after=...&created_before=...&status=...&limit=...` using `MemberContent`.
- [x] Verify missing, admin-cookie and invalid bearer requests are rejected; verify `limit` bounds and stable cursor paging.
- [x] Export OpenAPI and update the code-first snapshot; add no admin route.

## Task 4: Add versioned optional semantic indexing

**Files:** `backend/pyproject.toml`, `backend/poetry.lock`, `backend/app/core/config.py`, `backend/app/domains/knowledge/models.py`, `backend/app/domains/knowledge/embeddings.py`, `backend/alembic/versions/0008_knowledge_search.py`, `backend/tests/test_search.py`

- [x] Add `pgvector` Python support and migration for `vector` extension, an index row with model/dimension metadata, and a pending re-index job for eligible captures.
- [x] Define `CaptureEmbedding` as `(capture_id, model, dimensions, vector, indexed_at)` and enforce one row per capture/model.
- [x] Add `MIVERALTA_EMBEDDINGS_ENABLED=false`; require the OpenAI key and explicit embedding model when enabled. Tests use synthetic vectors and mock transport only.
- [x] Test version mismatch, retry/idempotency and query-ranking merge; verify lexical search remains available when semantic indexing is disabled.
- [x] On capture visibility change or deletion, remove vectors for records no longer eligible. Apply ACL before vector results are joined to capture content.
- [x] Run migration downgrade/upgrade through the test fixture and verify Alembic metadata parity (`No new upgrade operations detected`).

## Task 5: Persist topics and reviewable relationships

**Files:** `backend/app/domains/capture/assistant_types.py`, `backend/app/domains/knowledge/models.py`, `backend/app/domains/knowledge/search.py`, migration `0008_knowledge_search.py`, `backend/tests/test_search.py`

- [x] Extend structured extraction with bounded topic labels and earlier-message reference candidates; unknown sequence references fail validation.
- [x] Persist source sequence, target capture, model/prompt provenance, confidence and pending/accepted/rejected status. Only a documented high-confidence threshold may create an automatic obvious link; never merge records.
- [x] Test foreign-thread, private-target, stale-reference and repeated-resolution rejection; test accepted/rejected state retains original provenance and undo returns the link to its prior reviewable state.
- [x] Keep suggestions out of factual search summaries until accepted; include only currently authorized source/target references.

## Task 6: Expose typed Android conversation/search APIs

**Files:** `android/app/src/main/java/ru/miveralta/assistant/api/AuthApi.kt`, `api/model/Assistant.kt`, `conversation/ConversationRepository.kt`, Android API tests

- [x] Define Kotlin `Message`, `Interaction`, `ProposedAction`, `SearchHit` (including authorized related refs), relationship suggestions, and paginated responses matching the OpenAPI wire shape and discriminated `ResolveRequest`.
- [x] Add authenticated calls for current conversation, messages after sequence, pending interactions, interaction resolution with a UUID idempotency key, search, relationship review, and capture-status lookup.
- [x] MockWebServer tests verify query encoding, bearer auth, sequence catch-up, confirmation digest serialization, relationship review payloads, and capture-status lookup.

## Task 7: Restore chat over the durable capture queue

**Files:** `android/app/src/main/java/ru/miveralta/assistant/conversation/ConversationRepository.kt`, `AppViewModel.kt`, `android/app/src/test/java/ru/miveralta/assistant/conversation/ConversationRepositoryTest.kt`

- [x] On session restore, load the current conversation and latest message page; retain last sequence in state and fetch only `after_seq` for subsequent refresh.
- [x] Observe the existing per-enrollment capture queue; queued/uploading/failed captures remain visible with retry affordance and never cross enrollment.
- [x] After a queued capture is sent, refresh the conversation and poll processing state with bounded lifecycle-aware polling; stop when leaving chat or the app is backgrounded.
- [x] Test restart restoration, duplicate delivery idempotency and cancellation of polling.

## Task 8: Make Chat the Android start screen

**Files:** `android/app/src/main/java/ru/miveralta/assistant/ui/HomeScreen.kt`, `ChatScreen.kt`, `CaptureScreen.kt`, `ui/VoiceCapture.kt`, `android/app/src/main/res/values/strings.xml`, `values-ru/strings.xml`, Compose tests

- [x] Replace the capture/history toggle with a scrollable conversation and bottom text composer; Send queues a `CHAT_TEXT` capture with the existing idempotency mechanism.
- [x] Reuse `VoiceCapture` and preserve microphone permission, timer, stop, cancel, playback preview and send behavior.
- [x] Render assistant/user turns and local delivery states; keep input above the IME and restore scroll to the latest turn.
- [x] Add Compose tests for the chat-first destination, nonblank send gating, labeled voice controls, and large-font composer accessibility.

## Task 9: Add hamburger destinations and inline interactions

**Files:** `android/app/src/main/java/ru/miveralta/assistant/ui/HomeScreen.kt`, `ChatScreen.kt`, `SearchScreen.kt`, bilingual strings and Compose tests

- [x] Add History, Inbox, Search, Ideas, Trips, Tasks, Shopping, Recipes, Movies, Calendar, Notifications, Profile and Settings, plus Sign out, in a modal drawer. Preserve History, implement Inbox for pending interactions and relationship suggestions, and show localized unavailable messages for future domains.
- [x] Render pending clarification, choice and confirmation cards inline. Use typed answer/choice/confirm/reject requests, disable repeated taps, preserve retry idempotency keys, and surface stale/expired errors.
- [x] Search calls the member endpoint, shows empty/loading/retry states, snippets and authorized related refs; selecting a result fetches only the authorized capture detail.
- [x] Compose tests verify drawer selection/routes, inline confirmation/rejection, search-result selection, large-font/accessibility labels, and absence of dashboard/admin destinations.

## Task 10: Final contracts, docs and verification

**Files:** `docs/miveralta_assistant_specification_v1.3.md`, `deploy/README.md`, `contracts/openapi.json`, relevant tests

- [x] Document search ordering, semantic embedding opt-in, data sent externally, re-index and visibility cleanup, and that MIV-10 is the unchanged base.
- [x] Run `cd backend && poetry run ruff check . && poetry run ruff format --check . && poetry run mypy app tests scripts && poetry run pytest -q`.
- [x] Run `gradle -p android :app:testDebugUnitTest :app:assembleDebug` and backend OpenAPI/model parity checks.
- [x] Build the backend Docker image; inspect the diff for unexpected API, privacy or schema changes.
- [ ] Open one PR from the feature branch against `main`. Do not deploy or enable embeddings as part of this PR.
