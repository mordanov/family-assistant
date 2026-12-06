# Miveralta Assistant v1.3 Implementation Plan

> **For agentic workers:** Use superpowers:subagent-driven-development or superpowers:executing-plans when execution is authorized. Use the [ordered ticket backlog](2026-12-06-miveralta-v1.3-tickets.md) for tracking.

**Goal:** Deliver the complete Android-first assistant in one approved implementation effort, with internal milestones that each prove a working user journey.

**Architecture:** A FastAPI modular monolith runs API, worker, and scheduler processes from one image. PostgreSQL owns Assistant data; Family Kitchen, Movies, and Google own their respective external records. Native Android is the only Assistant client, including for administration.

**Tech stack:** Python 3.13, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, Poetry; PostgreSQL and pgvector; Kotlin, Compose Material 3, Hilt, Retrofit/OkHttp, Room, DataStore, WorkManager, Keystore, FCM; OpenAI, TMDB, Nginx, Compose, GitHub Actions.

This is an investigation and planning deliverable, not authorization to implement, modify sibling repositories, or deploy. The source is [specification v1.3](../../miveralta_assistant_specification_v1.3.md); decisions below clarify conflicts and add the approved Family Kitchen boundary.

## First delivery gate: Walking Skeleton

1. A non-production, signed Android APK opens a test screen and submits a UUID-tagged ping to an authenticated HTTPS staging route behind the existing Nginx.
2. The FastAPI route passes the probe principal and UUID to an application service; a repository writes or reads the single keyed PostgreSQL record. The API returns the persisted receipt. No assistant logic, production admin bypass, or third-party credentials.
3. Android renders the receipt, or a readable retryable error. A staging-only probe credential is injected for the test, not committed or embedded in a distributed build; the probe route is absent in production.

**Seams:** Android client submits `probe_id: UUID`; `POST /api/v1/probe` returns `probe_id: UUID` and `persisted_at: UTC datetime`; service `record_probe(principal, probe_id) -> ProbeReceipt`; repository `get_or_insert(principal_id, probe_id) -> ProbeReceipt`.

**Acceptance:** Send a ping on Android, restart the API and PostgreSQL with the staging volume preserved, and send the same UUID again. Android shows the same receipt and timestamp; one row exists. An unauthorized probe is rejected. This is a wiring checkpoint, not the release.

## What the investigation established

| Area | Evidence and implication |
| --- | --- |
| Assistant repo | The only tracked artifact was v1.3 (`cc2a4d5`); no code or domain glossary was present. There is nothing to migrate from here. |
| VPS | Read-only MCP snapshot: Docker 29.5.1, Nginx publishes 80/443, 52 running containers, about 3.2 GiB available memory, 14 GiB free disk and no swap. Recipes PostgreSQL is `postgis/postgis:16-3.4`; separate Reminders PostgreSQL 18 and Solfeo PostgreSQL 17 also run. This is a snapshot, not a capacity guarantee. |
| Deployment | `web-projects/web-folders/docker-compose.yaml:2`, `:380`, `:527`, `:757` shows shared PostgreSQL, backup-related config, Label, and Movies wiring. `nginx/nginx.conf:18` includes site configs. An additive site config is preferable to replacing the proxy. Live Compose version and `vector` availability were not verified. The MCP default backup directory contained zero-byte or 20-byte files; this does not establish whether other backups are healthy. No restore was attempted. |
| Movies | Unauthenticated live `GET /api/media` returned `401`; public OpenAPI probes did not return a schema. Local `backend/app/auth.py:46` accepts a web cookie or shared bot secret; no scoped Assistant credential was found. `backend/app/routers/resolve_router.py:124` accepts TMDB ID/type, enriches and inserts without an atomic duplicate guard. `backend/app/models.py:88` uses JSONB external IDs; `web/src/App.tsx:24` has no entry route. A title search is not an idempotency contract, nor is a catalog homepage an entry link. |
| Family Kitchen | `web-projects/family-kitchen-recipes/backend/app/main.py:44` mounts the recipes API; `api/recipes.py:240`, `:260` and `:458` cover list, create, and detail. Its current recipe model and search path do not establish Assistant-equivalent family/owner isolation. Its existing search and downstream menu, attachment, and other recipe access paths must be considered before storing private recipes. |
| Label System | `label-system/android/app/build.gradle.kts:15` and `.github/workflows/android.yml:136`–`:222` provide native package and signed APK build, verification, and publication precedents. Reuse the pattern, not its signing key, auth, database privileges, or printer integration. |
| Existing Reminders | Its running stack does not establish an integration requirement or a supported Assistant API. Assistant owns its reminder and notification lifecycles; no migration or sync is in scope. |

## Decisions and boundaries

- **Release shape:** Native Android only. The mentions of Web controls, Telegram/WEB diagram nodes, and Web management in §§4.3, 8.6 and 21.6, and “no Android app” in §2.3, are inconsistent with §§12 and 22. Follow the latter; the existing Movies website and an OAuth browser flow are not Assistant web clients.
- **Recipes:** Family Kitchen owns all saved recipes, public-to-family and private. Assistant owns the originating capture, unresolved draft/proposal, action, and permission-scoped reference, not a second saved recipe catalog. No private save is enabled until Kitchen isolation is proven end to end; missing access leaves a retryable draft, never a weaker-privacy save. Legacy Kitchen recipes stay in their existing experience; they are not automatically imported, indexed, or attributed to Assistant users.
- **Shared calendars:** Only explicitly enabled members with provider write permission may mutate a shared calendar; every Google mutation requires exact-action confirmation. A personal connection does not give other members access; shared calendar read visibility is explicitly configured, not inferred from OAuth discovery.
- **Reminders:** Omitted recipient means the family. Show the audience in the confirmation/receipt and let the requester switch to “Just me.” Default family delivery for ordinary unambiguous reminders; ask before broadening a private or sensitive request. A person explicitly named in a request must be disambiguated if needed; quiet hours and per-user channel preferences still apply.
- **Shopping:** Keep one active entry per normalized item in a list; re-adding it does not increment or overwrite quantity. An explicit quantity edit changes it; incompatible units go to a focused choice rather than a silent conversion. Show what was already on the list.
- **Movies:** An unambiguous, deduplicated add can be automatic only once the catalog operation is verified as low-impact and retry-safe. Keep the catalog authoritative. Do not use shared bot authentication, direct database writes from Assistant, or synthetic links as the final contract.
- **Deployment:** Prefer the existing shared PostgreSQL with an Assistant-only database and roles *if* pgvector, resource limits and safe provisioning are proven without an unrelated service restart/upgrade. Otherwise use a small isolated pgvector instance on the same VPS if measurements permit. Do not use another application's schema, credential, or volume. Prefer additive Nginx HTTPS routing and private backend networks. No Redis, separate vector service, or new VPS by default.
- **Distribution:** Private signed APK with a distinct application ID and key, verified upgrade path and operator-controlled distribution. Confirm production hostname/DNS, signing setup, and provider configuration before a live release; none is needed to build and test locally with fixtures.
- **Capture and privacy:** Private thread history is not durable family knowledge. Persist source before processing, promote only durable requested material, and expose only a separately authorized source reference or appropriate excerpt, never a private thread or attachment through a family result. Immutable means no in-place rewrite, not exemption from retention/deletion.

**Alternatives considered:** Reusing the shared host and, conditionally, its database avoids extra operations; a dedicated database trades some VPS capacity for isolation and is the planned fallback; combining Assistant with a sibling service or shared identity couples releases and weakens ownership boundaries without a user benefit. Cross-repo changes are limited to contracts required for Kitchen and Movies and the additive deployment configuration.

## Implementation sequence

Each new public boundary starts with its typed contract and an observable failing contract test, then implementation and an end-to-end check. Build backend and Android slices against the same versioned schemas. Backend layout follows v1.3 §5 (`backend/app/api/v1`, `core`, `domains`, `integrations`, `workers`, `scheduler`, `infrastructure`); Android uses `android/app/src/main` and paired test trees; operations live under `deploy/`. Internal gates below are dependencies, not separate user approval rounds.

| Gate | Scope | Proof before progressing |
| --- | --- | --- |
| 0. Wire and de-risk | VPS preflight, signed Android ping, API/error conventions; freeze cross-repo contracts early. | Persisted ping survives restart. Database option and rollout/rollback constraints recorded. |
| 1. Trust and capture | DB identity, enrollment/admin/device sessions, family/private authorization, API, jobs/outbox, text/audio/share/offline capture. | New member enrolls on Android; revoked devices fail; private data is isolated; a repeated offline upload becomes one immutable capture even if AI is down. |
| 2. Conversation and knowledge | Persisted threads, typed AI tools, clarification/confirmation, time resolution, search, provenance and Inbox. | A multi-turn trip query returns authorized citations, resolves replacements and ambiguous dates safely, and cannot execute an unapproved action. |
| 3. Everyday family workflows | Ideas, tasks, shopping, trips, notification infrastructure and reminders, all with real Android flows. | Family can use primary flows in-app; duplicates, permissions, quiet hours and retry behavior are visible and tested. |
| 4. External workflows | Kitchen and Movies contracts and Android journeys; Google OAuth and confirmation; reconcile retries/disconnects. | Three journeys work in contract fixtures and staging when credentials are available; unconfigured integrations show an honest status and preserve work. |
| 5. Release | Privacy lifecycle, observability, install/upgrade, backup/restore, CI, accessibility, and isolated deployment rehearsal. | Complete v1.3 sign-off, including build and integration evidence, restore drill and no regressions to sibling routes. |

## UX and release criteria

- Lead with Assistant chat and obvious text/mic entry. Use **On this device**, **Saved**, **Needs your input**, **Done**, and **Couldn’t complete** states that distinguish a local queue, durable capture, request awaiting input, and confirmed execution. Keep choices inline; Inbox is for recovery and review, not routine approvals. Resume a pending request after restart; resolve it exactly once.
- Show **Family** or **Private** at the point of saving, the audience for reminders, and the exact provider, calendar, change, and time zone for consequential actions. Accessibility checks include TalkBack, scalable text, focus/order, touch targets, notification permission denial, and guaranteed usability without audio.
- Release checks cover enrollment invariants in §16.1.1, family/private isolation including provider projections, permission-denied paths, ordering and retry races, upload and worker recovery, temporal DST cases, and unchanged Nginx sibling routes. Run backend lint/type/tests, migration on clean and upgrade paths, Compose validation, signed Android debug/release builds and install/upgrade, UI flows and versioned AI evaluation. Measure v1.3 latency targets with representative fixtures; distinguish app time from provider time.
- Restore DB, attachments, and required configuration into an isolated environment; validate content integrity and reconnect secrets without exposing them. Capture health/readiness, job backlog, failures, model/audio usage and latency without storing private content in logs.
- Live setup is conditional: staging/production DNS and TLS, PostgreSQL capability and backup location, OpenAI model/account, Google OAuth credentials and redirect registration, Firebase project/FCM, TMDB credentials and partner service credentials. No secrets, schemas, or live connectivity are assumed verified from a local checkout. Missing credentials do not excuse incomplete adapters or missing tests. No live deployment, sibling-repo change, or production write is part of this planning task.
