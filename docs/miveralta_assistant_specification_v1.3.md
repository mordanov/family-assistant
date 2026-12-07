# Miveralta Assistant

## Product and Technical Specification

**Version:** 1.3\
**Status:** Implementation-ready specification\
**Target:** GPT-6.2-Sol\
**Deployment model:** Self-hosted, Docker Compose\
**Primary user interface:** Native Android application\
**Default family timezone:** `Europe/Madrid`

------------------------------------------------------------------------

# 1. Mission and Execution Contract

## 1.1 Product vision

Miveralta Assistant is a family-oriented knowledge, planning, and
action-management platform.

Family members interact with the system primarily through a natural,
ongoing conversational assistant. They can discuss plans, ask questions,
correct earlier information, capture ideas, and request actions using
natural language or voice. The assistant maintains bounded conversational
context, organizes durable family knowledge, and retrieves it later. The platform also connects to specialized external systems such
as Google Calendar, TMDB, and the existing family movie catalog.

The system should provide one unified entry point for:

-   Ideas and things to remember.
-   Tasks and reminders.
-   Family shopping lists.
-   Trips and trip preparation.
-   Recipes.
-   Movies and entertainment.
-   Calendar events.
-   General family knowledge.

## 1.2 One-pass implementation requirement

Implement the complete platform described in this document in **one
end-to-end implementation pass**.

This means:

-   Do not stop after creating a project skeleton.
-   Do not stop after implementing authentication or the capture
    pipeline.
-   Do not deliver only an MVP or a partial prototype.
-   Do not treat the roadmap as a sequence of separate user approval
    gates.
-   Implement all specified domains, interfaces, integrations,
    background processing, security controls, tests, and deployment
    assets in the same implementation effort.

The work must still be organized internally into logical stages, but
those stages are an implementation strategy, not reasons to stop and
request another prompt.

The expected outcome is a complete, deployable application. If a
third-party service cannot be connected because credentials or access
are unavailable, implement its complete adapter and workflow, test it
using mocks or contract tests, and clearly identify the remaining
configuration requirement. Never pretend that an unverified external
operation succeeded.

## 1.3 User interaction sequence

Follow this sequence:

1.  **Analyze** --- inspect the specification, repository, existing
    infrastructure, and accessible integrations.
2.  **Clarify** --- ask the user one consolidated set of important
    questions about decisions that cannot safely or reliably be
    inferred.
3.  **Plan** --- prepare the final implementation plan and record
    important decisions.
4.  **Approve** --- obtain the user's explicit approval of the plan.
5.  **Implement** --- implement the complete application in one
    uninterrupted pass.
6.  **Validate** --- run tests, builds, migration checks, and deployment
    validation; report actual results.

Do not begin implementation before completing the planning and
clarification phase.

After the user approves the plan, do not interrupt implementation for
routine technical questions. Use engineering judgment for non-critical
choices and document assumptions. Ask again only if an unexpected issue
makes continuing unsafe or would materially change the agreed scope.

------------------------------------------------------------------------

# 2. Product Requirements

## 2.1 Core use cases

### Use case A: Capture an idea for a future trip

A family member sends:

> Bring fennel seeds from Russia.

Expected behavior:

1.  Persist the original message immediately.
2.  Identify the intent as an idea or planned item.
3.  Extract the item and relevant context.
4.  Assign appropriate tags, such as `Russia`, `shopping`, and `travel`.
5.  Associate it with the family knowledge base.
6.  Make it retrievable through questions such as:
    -   What do we want to bring from Russia?
    -   What should we prepare for our next trip to Russia?
    -   What items have we mentioned for the trip?

Search results must include references to the original capture.

### Use case B: Create or reschedule a calendar event

A family member sends:

> Tomorrow at 14:00 Vera has an English lesson, moved from 16:00.

Expected behavior:

1.  Transcribe the message if it is audio.
2.  Resolve the intended date and timezone.
3.  Identify the calendar operation.
4.  Search the connected calendars for matching events.
5.  If several events match, ask the user to disambiguate.
6.  Present the proposed change.
7.  Obtain confirmation before modifying the calendar.
8.  Execute the change through Google Calendar.
9.  Store the external event reference and action result.
10. Notify the user.

### Use case C: Add a movie to the family catalog

A family member sends:

> Add the movie The Chef's Diaries to our watchlist.

Expected behavior:

1.  Identify movie-related intent.
2.  Search TMDB.
3.  Resolve ambiguous titles.
4.  Check whether the movie already exists in the family catalog.
5.  Add it through the existing Movies application API.
6.  Return a link to the catalog entry.

### Use case D: Family shopping list

A family member sends:

> Add milk, eggs, and apples to the shopping list.

Expected behavior:

1.  Extract individual items and quantities if specified.
2.  Check for matching active list entries.
3.  Avoid accidental duplicates.
4.  Add or update the appropriate family shopping list.
5.  Confirm the result in the Android application.

### Use case E: Save a recipe

A family member sends a recipe as text or a supported link.

Expected behavior:

1.  Capture the original input.
2.  Extract recipe title, ingredients, quantities, instructions, and
    source.
3.  Ask for clarification when essential information cannot be reliably
    extracted.
4.  Save the normalized recipe.
5.  Preserve the original source and attribution.

### Use case F: Search family knowledge

A family member asks:

> What did we decide about the summer holidays?

Expected behavior:

1.  Search authorized captures, entities, and relationships.
2.  Rank relevant records using hybrid search.
3.  Generate a concise answer grounded in retrieved information.
4.  Include source references.
5.  Clearly indicate uncertainty or conflicting information.

## 2.2 Product principles

1.  **Capture first:** Never lose a message because AI processing
    failed.
2.  **Immutable originals:** Preserve the original user input.
3.  **AI-assisted, backend-controlled:** AI proposes interpretations;
    backend code enforces authorization and business rules.
4.  **Human-in-the-loop:** Require confirmation for consequential or
    ambiguous external operations.
5.  **Family-first:** Family membership and visibility are core
    data-model concepts.
6.  **Native-first, API-driven:** the Android application is the primary client of a stable backend API.
7.  **Modular monolith:** Use one deployable backend codebase with
    well-defined domain modules.
8.  **Integration-first:** Existing applications remain owners of their
    respective data.
9.  **Extensible domains:** Adding a domain must not require rewriting
    the central capture pipeline.
10. **Low operational complexity:** Prefer existing infrastructure and
    avoid unnecessary services.

## 2.3 Confirmed product decisions

The following decisions are confirmed and are requirements, not open
questions for the implementation agent.

| Decision | Selected behavior | Product consequence |
|---|---|---|
| Interaction model | `assistant` | The primary experience is a conversational assistant, not a capture-only inbox. |
| Relationships | `both` | Create only highly reliable, obvious relationships automatically; suggest uncertain relationships for user approval. |
| Autonomy | `safe` | Execute low-risk, reversible, clearly authorized operations automatically; require confirmation for consequential, destructive, externally visible, or ambiguous operations. |
| Memory visibility | `family` | Family visibility is the default for durable family knowledge. Users can explicitly mark an item private. |
| Client platforms | Android assistant and admin-only Web UI | Kotlin + Jetpack Compose for members. No web assistant, PWA, Telegram bot, or iOS client in v1.3. |
| Ordinary-user authentication | Administrator-approved enrollment | User enters display name, receives a 12-digit code in three groups, and waits for manual administrator approval. No ordinary-user password or email required. |
| Administrator authentication | Username/password bootstrap | Dedicated administrator account bootstrapped from `.env`; store Argon2id hash and use environment credential only for controlled bootstrap/recovery. |

These choices must be reflected consistently in API contracts, database
constraints, prompts, tool policies, Android UX, and tests. Do not
reopen these decisions during initial implementation unless repository
inspection reveals a concrete contradiction or safety issue.

## 2.4 Primary interaction: conversational assistant

The assistant must support multi-turn conversations as a first-class
product workflow. The user should be able to say, for example:

- “We are thinking about going to Portugal in June.”
- “What should we prepare for that trip?”
- “Add the beach towels to the list.”
- “Actually, make that the second week of July.”

The assistant should resolve references to prior turns and relevant stored
records, ask concise follow-up questions when required, and distinguish
between discussion, durable memory capture, and requested actions. It must
not turn every statement into a task or persist every conversational
utterance as durable knowledge.

The Inbox remains available as a review and exception-management surface,
but it is not the primary interaction model. Users should not be forced
through a capture-confirm-review workflow for routine low-risk requests.

------------------------------------------------------------------------

# 3. Users, Families, Identity, and Permissions

## 3.1 User model

The application supports multiple users belonging to a family.

The same installed Android application serves all family members. Each
person has an application identity and one or more explicitly enrolled
devices; no Google account or Android OS account is used as the identity.

Each application user has:

-   Unique user ID.
-   Display name.
-   Role (`administrator` or `member`).
-   Account status (`active`, `disabled`, or `pending` where applicable).
-   Membership in one or more families.
-   One or more separately enrolled Android devices.
-   No email address or password is required for ordinary members.
-   Individual external integration connections.

The initial product is intended for one family, but the data model must
support multiple families.

## 3.2 Roles

| Role | Description |
|---|---|
| `administrator` | Dedicated Web UI identity. Can approve/reject enrollment, manage users/devices, configure family settings and integrations, and review the administrative audit log. Cannot enroll an Android device or use the assistant with this identity. |
| `member` | Ordinary family user. Can use assistant and family features, but cannot approve registrations or administer users/system settings. |

The administrator is a real database identity with a normal user ID and
family membership plus the administrator role. Do not implement the
administrator as a hard-coded bypass identity. The initial administrator
is bootstrapped from environment configuration.

A person who also wants to use the Android assistant enrolls separately
as a `member`, with a distinct user identity.

Do not assume the administrator can read every private record. Private
record access follows the same explicit visibility policy unless the
product deliberately defines a narrowly scoped administrative exception.
User/device administration must not grant blanket access to private
content.

Do not assume that an administrator can read every private record.
Private-record access must follow an explicit policy.

## 3.3 Visibility

Supported visibility values:

-   `family` (default for durable family knowledge and newly created shared records)
-   `private` (explicit opt-out selected by the user or required by a sensitive-data policy)

Every family-scoped record must contain `family_id`, `created_by`,
`visibility`, and, where applicable, `owner_id` and `assignee_id`. Use
explicit record-level grants only for domains that need sharing beyond
the family/private baseline; do not build a generic ACL framework unless
a concrete use case requires it.

Default behavior:

- New ideas, trip notes, recipes, shopping items, and general family
  knowledge are `family` unless the user says otherwise.
- Personal conversations or information that is clearly about an
  individual's private matter must not be silently promoted to family
  memory. Ask whether to save it privately or to the family when the
  intended scope is unclear and the distinction matters.
- Users can explicitly say “keep this private” or change visibility later.
- A private record is visible only to its owner/creator under the
  applicable ownership policy. Family administrators do not automatically
  gain access to private content.

A family record is visible to authorized members of the relevant family.
Authorization must be enforced by backend services and repositories.
Never rely on frontend filtering, model-generated filters, or prompts for
access control. The family default is a product default, not permission
to expose all conversation history: private conversation state and
private captures remain isolated.

## 3.4 Account model and administrator-approved Android enrollment

There is no public self-service registration and no username/password
authentication for ordinary family members. A person enters their display
name in the Android application and receives a one-time enrollment code.
An administrator manually enters that code in the administrator UI and
approves the request.

The enrollment code format is exactly three groups of four decimal digits,
for example `4821-7390-1564`. Generate it with a cryptographically secure
random number generator. Treat it as a short-lived approval reference, not
as a password or an authenticated session.

Enrollment workflow:

1. The app collects a display name and requests an enrollment challenge.
2. The backend creates a pending registration request and returns the
   formatted 12-digit code plus a separate high-entropy opaque polling
   credential. The polling credential is stored only in Android app
   private storage and is never displayed as the human-readable code.
3. The app displays the code and waits for approval. It may poll using the
   opaque credential with bounded backoff.
4. The administrator opens the protected admin area, enters the code,
   reviews the requested display name and request metadata, and explicitly
   approves or rejects it.
5. On approval, the backend creates or activates the ordinary user and
   binds the requesting device. The app receives a device-bound session
   bootstrap response and transitions to the assistant.
6. On rejection, expiration, or cancellation, the request cannot be
   reused. The app must start a new request.

Requirements:

- Enrollment requests expire after 10 minutes by default.
- Codes are single-use and stored only as a keyed hash or secure hash
  suitable for lookup; never log or persist the raw code.
- Enforce uniqueness among active codes and use constant-time comparison
  where applicable.
- Rate-limit request creation, administrator code attempts, and polling.
- Use generic responses that do not disclose whether a guessed code is
  valid, expired, or belongs to a particular person.
- Limit failed administrator code attempts and audit them.
- Administrator must see enough context to identify the person but must
  not receive the opaque polling credential.
- A pending request grants no family data access and no authenticated API
  session.
- Do not silently approve requests based on display name or device data.
- Support cancellation and expiration cleanup.
- Allow multiple Android devices per user. Each device is separately
  enrolled, named, listed, and revocable.
- Reinstalling the app or adding a new device requires a new approval.
- A returning approved device uses its valid refresh session; it does not
  repeat enrollment on every app launch.

Distinguish a new person registration from enrollment of an additional
device for an existing user. The admin UI should offer a deliberate
choice when approving: create a new family member or attach the device to
an existing member. Never merge accounts based only on matching names.

The initial deployment supports one family, while retaining `family_id`
in the data model for future multi-family isolation.

------------------------------------------------------------------------

# 4. Architecture and Technology

## 4.1 Architecture style

Use a **modular monolith**.

The backend is one Python application deployed as separate processes:

-   API server.
-   Background worker.
-   Scheduler.

These processes share the same application codebase and PostgreSQL
database.

Avoid microservices, Kubernetes, Redis, or an external message broker
unless inspection reveals a concrete requirement that cannot reasonably
be met by the existing stack.

## 4.2 Technology stack

  Component                Technology
  ------------------------ -------------------------
  Backend                  Python 3.13
  API                      FastAPI
  ORM                      SQLAlchemy 2
  Migrations               Alembic
  Validation               Pydantic v2
  Dependency management    Poetry
  Android client            Kotlin
  Android UI                Jetpack Compose + Material 3
  Android architecture      MVVM / unidirectional data flow
  Android DI                Hilt
  Networking                Retrofit + OkHttp
  Local persistence         Room + DataStore
  Background work           WorkManager
  Push notifications        Firebase Cloud Messaging (FCM)
  Secure device credentials Android Keystore
  Database                 PostgreSQL
  Vector search            pgvector
  AI                       OpenAI API
  Background jobs          PostgreSQL-backed queue
  Reverse proxy            Nginx
  Deployment               Docker Compose
  Testing                  Pytest
  Linting and formatting   Ruff
  Type checking            mypy or Pyright
  CI/CD                    GitHub Actions

Use currently supported versions compatible with the inspected
environment. Do not blindly upgrade existing production infrastructure.

## 4.3 Logical architecture

``` mermaid
flowchart TB
    subgraph CLIENT["Native Android Client"]
        ANDROID["Native Android App"]
    end

    subgraph ADMIN_CLIENT["Administration"]
        WEB["Admin-only Web UI"]
    end

    subgraph BACKEND["FastAPI Modular Monolith"]
        API["API Layer"]
        AUTH["Identity & Access"]
        CAP["Capture Engine"]
        AI["AI Orchestrator"]
        DOM["Domain Services"]
        ACT["Action Engine"]
        KNOW["Knowledge Engine"]
    end

    subgraph WORKERS["Background Processes"]
        CW["Capture Worker"]
        AW["Action Worker"]
        EW["Embedding Worker"]
        SCH["Scheduler"]
    end

    subgraph STORAGE["Persistence"]
        DB[("PostgreSQL + pgvector")]
        FS[("File Storage")]
    end

    subgraph EXTERNAL["External Services"]
        OAI["OpenAI"]
        GC["Google Calendar"]
        TMDB["TMDB"]
        MOV["Movies Catalog"]
    end

    ANDROID --> API
    WEB --> API
    API --> AUTH
    API --> CAP
    CAP --> DB
    CAP --> FS
    DB --> CW
    CW --> AI
    AI --> OAI
    AI --> DOM
    DOM --> ACT
    ACT --> AW
    AW --> GC
    AW --> TMDB
    AW --> MOV
    DB --> EW
    EW --> KNOW
    KNOW --> DB
    SCH --> DB
```

## 4.4 Responsibilities

### API layer

-   REST endpoints.
-   Authentication.
-   FCM.
-   Input validation.
-   Request authorization.
-   Response serialization.

### Capture engine

-   Receive text and audio.
-   Persist original messages.
-   Manage attachments.
-   Enqueue processing jobs.
-   Track processing status.

### AI orchestrator

-   Audio transcription.
-   Intent classification.
-   Entity extraction.
-   Structured output validation.
-   Context retrieval.
-   Domain tool selection.

### Domain services

-   Ideas.
-   Tasks.
-   Calendar.
-   Movies.
-   Recipes.
-   Shopping.
-   Trips.
-   Reminders.

### Action engine

-   Action planning.
-   Confirmation management.
-   External operation execution.
-   Idempotency.
-   Audit logging.

### Knowledge engine

-   Full-text search.
-   Vector search.
-   Hybrid search.
-   Context retrieval.
-   Summarization.
-   Entity relationships.

### Integration adapters

External service-specific logic must remain isolated from domain
business logic.

------------------------------------------------------------------------

# 5. Repository Structure

Use a single Git repository.

``` text
miveralta-assistant/
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── Dockerfile
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── api/
│   │   │   ├── dependencies.py
│   │   │   ├── middleware.py
│   │   │   └── v1/
│   │   │       ├── auth.py
│   │   │       ├── captures.py
│   │   │       ├── inbox.py
│   │   │       ├── tasks.py
│   │   │       ├── search.py
│   │   │       ├── integrations.py
│   │   │       └── families.py
│   │   ├── core/
│   │   │   ├── capture/
│   │   │   ├── ai/
│   │   │   ├── actions/
│   │   │   ├── knowledge/
│   │   │   ├── identity/
│   │   │   └── security/
│   │   ├── domains/
│   │   │   ├── ideas/
│   │   │   ├── tasks/
│   │   │   ├── calendar/
│   │   │   ├── movies/
│   │   │   ├── recipes/
│   │   │   ├── shopping/
│   │   │   ├── trips/
│   │   │   └── reminders/
│   │   ├── integrations/
│   │   │   ├── openai/
│   │   │   ├── google_calendar/
│   │   │   ├── tmdb/
│   │   │   └── movies_catalog/
│   │   ├── workers/
│   │   │   ├── runner.py
│   │   │   ├── capture_worker.py
│   │   │   ├── action_worker.py
│   │   │   └── embedding_worker.py
│   │   ├── scheduler/
│   │   │   └── scheduler.py
│   │   └── infrastructure/
│   │       ├── database/
│   │       ├── storage/
│   │       ├── queue/
│   │       └── logging/
│   ├── migrations/
│   └── tests/
│       ├── unit/
│       ├── integration/
│       ├── api/
│       └── fixtures/
├── android/
│   ├── settings.gradle.kts
│   ├── build.gradle.kts
│   ├── app/
│   │   ├── build.gradle.kts
│   │   └── src/
│   │       ├── main/
│   │       │   ├── AndroidManifest.xml
│   │       │   └── java/.../
│   │       │       ├── app/
│   │       │       ├── core/
│   │       │       ├── data/
│   │       │       ├── domain/
│   │       │       ├── feature/
│   │       │       │   ├── enrollment/
│   │       │       │   ├── assistant/
│   │       │       │   ├── inbox/
│   │       │       │   ├── tasks/
│   │       │       │   ├── shopping/
│   │       │       │   ├── trips/
│   │       │       │   ├── recipes/
│   │       │       │   ├── movies/
│   │       │       │   ├── calendar/
│   │       │       │   ├── search/
│   │       │       │   ├── notifications/
│   │       │       └── navigation/
│   │       └── test/
│   └── gradle/
├── admin-web/
├── deploy/
│   ├── docker-compose.yml
│   ├── nginx/
│   ├── scripts/
│   └── backups/
├── docs/
│   ├── architecture.md
│   ├── database.md
│   ├── api.md
│   ├── integrations.md
│   └── decisions/
├── .env.example
├── .gitignore
└── README.md
```

The structure is a recommended organization, not a requirement to create
empty directories. Create modules as real implementation requires.

Each domain module should expose a clear public service interface.
Domain modules must not import each other's internal implementation for
business operations. Cross-domain operations should use application
services or explicit public interfaces.

------------------------------------------------------------------------

# 6. Database Design

## 6.1. Data separation

The database must distinguish between:

1.  Original user input.
2.  AI interpretations.
3.  Normalized domain entities.
4.  External actions.
5.  Integrations and external resource references.
6.  Search indexes and embeddings.

This separation preserves original messages and supports reprocessing
without data loss.

## 6.2. Core entities

### Identity and device enrollment

-   `families`
-   `users` (role, status, display name; no ordinary-user password)
-   `family_memberships`
-   `devices` (platform, device label, public key where used, status, last seen)
-   `registration_requests` (display name, code hash, polling-token hash,
    request type, expiry, status, reviewed_by, reviewed_at)
-   `sessions` (hashed refresh-token material, device binding, expiry,
    revocation metadata)
-   `administrator_credentials` or equivalent administrator credential
    fields (Argon2id password hash and rotation metadata)
-   `audit_events`

### Capture

-   `captures` (immutable source records)
-   `attachments`
-   `capture_processing_runs`
-   `capture_interpretations`
-   `inbox_items` (reviewable work items; not the source of truth)
-   `capture_entity_links`

### Knowledge and domains

-   `entities`
-   `entity_relations`
-   `ideas`
-   `tasks`
-   `movie_refs`
-   `recipe_refs`
-   `shopping_lists`
-   `shopping_items`
-   `trip_refs`
-   `calendar_event_refs`
-   `reminders`
-   `topics` / `projects`
-   `entity_relation_suggestions` (pending user review)

### Actions and integrations

-   `actions`
-   `action_logs`
-   `conversations`
-   `conversation_messages`
-   `pending_interactions`
-   `notifications`
-   `notification_deliveries`
-   `integrations`
-   `integration_resources`
-   `external_resources`
-   `jobs`
-   `outbox_events`
-   `audit_events`
-   `embeddings`

## 6.3. Conceptual ERD

``` mermaid
erDiagram
    FAMILIES ||--o{ FAMILY_MEMBERSHIPS : has
    USERS ||--o{ FAMILY_MEMBERSHIPS : belongs
    USERS ||--o{ DEVICES : owns
    USERS ||--o{ SESSIONS : has
    USERS ||--o{ REGISTRATION_REQUESTS : requests

    USERS ||--o{ CAPTURES : creates
    FAMILIES ||--o{ CAPTURES : owns
    CAPTURES ||--o{ ATTACHMENTS : contains
    CAPTURES ||--o{ CAPTURE_INTERPRETATIONS : interpreted
    CAPTURES ||--o{ CAPTURE_ENTITIES : references

    FAMILIES ||--o{ ENTITIES : owns
    ENTITIES ||--o{ CAPTURE_ENTITIES : referenced
    ENTITIES ||--o{ ENTITY_RELATIONS : related

    ENTITIES ||--o| IDEAS : typed
    ENTITIES ||--o| TASKS : typed
    ENTITIES ||--o| MOVIE_REFS : typed
    ENTITIES ||--o| RECIPE_REFS : typed
    ENTITIES ||--o| SHOPPING_ITEMS : typed
    ENTITIES ||--o| TRIP_REFS : typed
    ENTITIES ||--o| CALENDAR_EVENT_REFS : typed
    ENTITIES ||--o| REMINDERS : typed

    CAPTURES ||--o{ ACTIONS : generates
    ACTIONS ||--o{ ACTION_LOGS : records

    FAMILIES ||--o{ INTEGRATIONS : connects
    USERS ||--o{ INTEGRATIONS : authorizes

    CAPTURES ||--o{ EMBEDDINGS : indexed
    ENTITIES ||--o{ EMBEDDINGS : indexed
```

## 6.4. Capture model

A capture should include at least:

-   `id`
-   `family_id`
-   `created_by`
-   `source`
-   `source_message_id`
-   `original_text`
-   `status`
-   `visibility`
-   `created_at`
-   `updated_at`

Original content is immutable. Corrections to interpretation or
normalized records must not alter the original message.

Reprocessing creates a new interpretation record rather than overwriting
historical interpretations. A capture is not itself an Inbox item: one
capture may create several domain entities, multiple captures may enrich
one entity, and an Inbox item may group related unresolved work. The
original capture remains immutable regardless of later edits.

Use source-scoped idempotency constraints to prevent duplicate client submissions. The uniqueness key must include the relevant bot/account or
source scope where needed.

## 6.5. Interpretation model

Store:

-   Capture reference.
-   Intent.
-   Confidence.
-   Extracted structured data.
-   Model identifier.
-   Prompt/schema version.
-   Creation timestamp.
-   Validation or processing errors.

## 6.6. Entity model

Entities represent normalized domain objects.

Examples:

-   Idea.
-   Task.
-   Movie reference.
-   Recipe.
-   Shopping item.
-   Trip.
-   Calendar event reference.
-   Reminder.

Use typed extension tables for structured domain-specific fields. Do not
put every domain attribute into an unrestricted JSON document.

Use JSONB for flexible metadata where appropriate, not as a substitute
for relational modeling.

## 6.7. Relationships and topics

A capture or entity may relate to multiple topics or projects.

Examples:

-   Trip to Russia.
-   Home renovation.
-   Children's education.
-   Summer holidays.

Use explicit entity relationships and optional tags. Do not rely
exclusively on tags for semantic relationships.

Relationship policy (`both`):

- Automatically create relationships only when the relationship type
  and target are unambiguous and confidence is high under a calibrated,
  documented threshold. Examples include an item explicitly added to an
  already identified trip or a task explicitly linked to an event.
- For plausible but uncertain links, create an `entity_relation_suggestions`
  record with source, target, relation type, confidence, rationale,
  provenance, and status (`pending`, `accepted`, `rejected`, `expired`).
- Surface suggestions in the conversation or Inbox without blocking the
  user's original request. Support accept, reject, and undo.
- Never auto-merge distinct entities, people, trips, or projects based
  only on semantic similarity. Merge/split operations require explicit
  user confirmation and an audit record.
- Preserve provenance: distinguish user-stated relationships from
  AI-inferred relationships.

## 6.8. Visibility and ownership

Every family-owned entity must include:

-   `family_id`
-   `created_by`
-   `visibility`

Repositories must apply family and visibility restrictions before
returning data to application services or AI context builders. Keep
`created_by` (provenance), `owner_id` (accountability/control), and
`assignee_id` (who is expected to act) semantically distinct. A user may
create a task assigned to another family member only when the domain
policy permits it; assignment must not grant access to unrelated private
records. Record ownership/assignment changes in the audit trail.

Consider PostgreSQL Row Level Security as an additional defense, but do
not use it as a substitute for clear application-level authorization.

## 6.9. Embeddings

Use pgvector.

Store the embedding model and vector dimensions explicitly. Do not mix
vectors from different embedding spaces in the same vector index.

Provide a migration/re-embedding strategy if the embedding model
changes.

## 6.10. Migrations

All schema changes must be delivered through Alembic migrations.

Migrations must be repeatable in development and safely applicable to
the intended deployment environment. Do not modify production data
destructively without explicit authorization and a documented migration
plan.

------------------------------------------------------------------------

# 7. Capture Processing Pipeline

## 7.1. Supported inputs

Required: - Native Android text input, voice recordings, shared text/URLs, and file attachments.

The design should allow future support for: - Uploaded audio. -
Images. - Documents. - Video. - Forwarded messages. - External links.

## 7.2. Processing lifecycle

Suggested capture statuses:

``` text
received
processing
processed
needs_review
failed
```

A capture must never be deleted automatically because processing failed.

Failed captures must remain visible and retryable.

## 7.3. Processing flow

``` mermaid
sequenceDiagram
    participant U as User
    participant C as Client
    participant API as FastAPI
    participant DB as PostgreSQL
    participant W as Worker
    participant AI as OpenAI

    U->>C: Text or voice message
    C->>API: Incoming message
    API->>DB: Save immutable Capture
    API->>DB: Enqueue processing Job
    API-->>U: Accepted

    W->>DB: Claim Job
    W->>AI: Transcribe if audio
    AI-->>W: Transcription
    W->>AI: Extract intent and entities
    AI-->>W: Structured result
    W->>DB: Save Interpretation
    W->>DB: Create or update domain records
    W->>DB: Complete Job
    W-->>U: Processing result
```

Capture persistence and job creation must happen in the same database
transaction.

------------------------------------------------------------------------

# 8. AI Orchestration

## 8.1. Intent taxonomy

Implement a versioned intent registry. Initial intents include:

  Intent                  Description
  ----------------------- ------------------------------
  `idea.create`           Create an idea
  `task.create`           Create a task
  `task.complete`         Complete a task
  `knowledge.search`      Search stored information
  `knowledge.summarize`   Summarize related records
  `calendar.create`       Create calendar event
  `calendar.reschedule`   Reschedule event
  `calendar.cancel`       Cancel calendar event
  `movie.add`             Add movie
  `recipe.save`           Save recipe
  `shopping.add`          Add shopping item
  `shopping.complete`     Mark shopping item purchased
  `trip.create`           Create or update trip
  `reminder.create`       Create reminder

The system must support multiple intents or entities in a single message
when appropriate. If the interpretation is ambiguous, ask a clarifying
question instead of silently choosing a potentially harmful action.

## 8.2. Structured extraction

Use Pydantic models and OpenAI Structured Outputs where supported.

Example output:

``` json
{
  "intent": "idea.create",
  "confidence": 0.97,
  "subject": "Fennel seeds",
  "description": "Bring from Russia",
  "entities": [
    {"type": "item", "name": "Fennel seeds"},
    {"type": "location", "name": "Russia"}
  ],
  "tags": ["russia", "shopping", "travel"],
  "scope": "family",
  "requires_clarification": false
}
```

Version schemas and prompts. Store model identifier, prompt version,
structured output, confidence, processing timestamp, and validation
errors.

## 8.3. Execution policies

  -----------------------------------------------------------------------
  Operation                           Default policy
  ----------------------------------- -----------------------------------
  Save an idea                        Automatic

  Create a simple task                Automatic when clearly requested, scoped, and reversible

  Assign tags                         Automatic

  Search knowledge                    Automatic

  Summarize records                   Automatic

  Add an unambiguous movie            Automatic after duplicate checks

  Add shopping items                  Automatic, with duplicate handling

  Create a reminder                   Automatic if date/time and
                                      recipient are unambiguous

  Modify Google Calendar              Confirmation required

  Cancel calendar event               Confirmation required

  Delete records                      Confirmation required

  Modify another user's private data  Forbidden

  Ambiguous operation                 Ask for clarification
  -----------------------------------------------------------------------

Confidence is not authorization. A high confidence score must never
bypass permission checks or confirmation requirements.

## 8.4. AI provider abstraction

Implement an AI provider interface with operations equivalent to:

``` python
class AIProvider(Protocol):
    async def transcribe(self, audio: AudioInput) -> TranscriptionResult: ...
    async def extract(self, text: str, context: AIContext) -> ExtractedIntent: ...
    async def embed(self, texts: list[str]) -> list[list[float]]: ...
    async def summarize(
        self,
        query: str,
        documents: list[Document],
    ) -> Summary: ...
```

Use appropriate model configurations for transcription, extraction,
embeddings, and complex reasoning. Use currently available OpenAI API
models and documented capabilities; do not assume a particular model
identifier will remain available.

## 8.5. Context management

Provide only the context required for each request:

-   Current user.
-   Family ID.
-   Current date and timezone.
-   Available categories.
-   Relevant entities.
-   Relevant historical captures.
-   Authorized tools.

Never send the entire family database to the model.

## 8.6. Conversational state management

The conversational assistant is the primary interaction model. Implement
persisted conversation state rather than treating each message as an
isolated classification request.

Required concepts:

- `conversations`: user/family-scoped conversation threads, channel,
  participants, timestamps, and lifecycle state.
- `conversation_messages`: ordered user, assistant, and tool messages
  with source references and retention metadata.
- `pending_interactions`: outstanding clarification, confirmation, or
  choice requests, including expiry and one-time resolution state.
- Short-term conversational context, assembled selectively for each turn.
- Durable knowledge and domain records, stored separately from raw chat.

Context assembly must retrieve only the relevant recent turns and
permission-filtered durable records. Do not send the entire conversation
history or family knowledge base to the model. The assistant must be able
to resolve references such as “that trip”, “the earlier lesson”, and
“add two more” when supported by the authorized context. If the referent
is ambiguous, ask one focused clarification.

A conversational message is not automatically a durable memory item.
Persist durable facts, plans, and requested records through the capture
and domain pipeline, retaining provenance to the originating message.
Support correction and retraction without rewriting immutable originals.

Pending interactions must be idempotent, expire safely, and be bound to
the initiating user/family and intended action. Android confirmation and
action controls resolve the backend interaction. The admin Web UI does
not resolve member conversations or assistant actions.

The capture worker appends a private assistant response in the same
transaction as the interpretation and job completion. It uses at most eight
earlier messages from the owner's thread; choices or clarification answers
also carry their original question. Conversation corrections and retractions
reference an earlier turn and exclude it from subsequent AI context without
modifying the original. Discussion creates no family record. Extracted
intents are proposals only; server authorization and execution remain separate.

## 8.7. Temporal resolution and context

Implement a dedicated temporal-resolution layer used by conversation,
search, reminders, tasks, and calendar workflows.

It must resolve relative expressions using the current timestamp and
`Europe/Madrid`, while preserving the original phrase and resolution
metadata. Handle dates, times, ranges, recurrence, vague periods,
uncertain dates, and references such as “tomorrow”, “next Friday”,
“before summer”, and “in two weeks”.

Requirements:

- Obtain current time from the backend clock; never trust the model's
  assumed current date.
- Store instants in UTC and retain the relevant IANA timezone and
  local-time intent for calendar-like records.
- Detect daylight-saving transitions and ambiguous/nonexistent local times.
- Distinguish an event, a task due date, a reminder trigger, an idea,
  and a vague future intention. Do not infer a task or reminder merely
  because a future date is mentioned.
- Ask for clarification when date interpretation changes a consequential
  operation or multiple interpretations are plausible.
- Support recurrence rules and exception dates without flattening a
  recurring series into unrelated events.
- Preserve temporal provenance: original phrase, resolved value,
  timezone, confidence, and resolver version.

**MIV-09 resolver behavior.** Conversation uses the server's capture receipt
timestamp and the family's IANA timezone (default `Europe/Madrid`), so
retries do not change what “tomorrow” meant. The resolver supports ISO
calendar dates and a bounded set of English and Russian phrases: relative
days and weeks, weekdays, named windows such as “next week”, and date
ranges with an inclusive last day in the input and an exclusive end in
the result. “Next Friday” means the first Friday strictly after the
anchor's local date; bare “Friday” on a Friday requires clarification.
Combining a supported date with a wall-clock time
can produce a UTC instant; a date alone does not imply midnight. DST gaps,
unqualified DST overlaps and ambiguous date formats do not produce an
instant. An explicit UTC offset can select one occurrence of an overlap.
Vague periods such as “before summer” provide context, not a trigger.

A recurrence is one local-time series with a timezone, frequency
(daily, weekly, monthly or yearly), interval, optional last date, and
exception dates. Expansion is read-only and limited to a requested window
of up to 366 days. Weekly rules may select weekdays; monthly/yearly
occurrences with no matching day are skipped. DST gaps and overlaps are
returned for review, not silently shifted or selected.

Conversation proposals quote timing from the current turn. The backend
stores versioned resolutions with the private interpretation and routes
unsupported or ambiguous timing on time-sensitive proposals to private
clarification. Reminder and calendar create/reschedule proposals require
an explicit instant at this stage. The backend does not convert a
recurring request or competing times into a single instant. Clarification
asks for the complete date and time in the same message. The resolver
does not execute actions or persist standalone events.

## 8.8. Safe autonomy policy

The autonomy mode is `safe`. Apply a risk-based policy, not a single
confidence threshold.

Automatically execute only operations that are all of the following:

- Clearly requested or an established, predictable consequence of the
  user's request.
- Within the actor's permissions and the selected family/private scope.
- Low impact, reversible, and idempotent or protected by deduplication.
- Unambiguous in target, values, and recipient.

Examples of normally automatic operations: searching authorized family
knowledge, saving an explicitly requested family idea, adding a clearly
identified item to a family shopping list, marking the user's own task
complete, and creating a simple reminder when time and recipient are
clear.

Require explicit confirmation before: sending messages to third parties,
creating or modifying shared calendar events, cancelling events, making
purchases or bookings, deleting data, changing permissions or
visibility in a way that exposes private information, assigning work to
another person, or performing any costly, externally visible,
hard-to-reverse, or materially ambiguous operation.

Never execute an action merely because the model proposed it. The
backend must independently validate the actor, scope, target, policy,
preconditions, and confirmation token. A confirmation must summarize
the exact action and consequences. Changes to the action after
confirmation invalidate the confirmation. Support cancellation and
undo where feasible. Record policy decision, confirmation, execution
result, and idempotency key in the audit trail.

**MIV-10 initial action.** The only model-suggested action connected to an
executor is sharing an earlier, private, text-only note with the family.
Other suggestions remain review-only. The backend resolves the reference
inside the member's conversation and shows the exact note and audience.
Confirmation binds the action, member, target version, and expiry; an
answer typed into conversation cannot confirm it. The visibility write,
confirmation, and audit entries commit together. A retry with the same
idempotency key and payload returns the original resolution. A changed or
superseded target requires a fresh request.

No external action adapter is enabled by this change. An adapter must
support reconciliation by a stable operation identifier before it can
join the allowlist: a timeout after sending is not proof of failure, and
an unknown outcome must not trigger another write or be reported as success.

## 8.9. Tool execution boundary

The LLM must not directly access the database, secrets, or arbitrary
HTTP endpoints.

Expose a restricted set of typed domain tools. For each tool call:

1.  Validate arguments.
2.  Resolve the authenticated actor.
3.  Enforce family membership and visibility.
4.  Apply domain policies.
5.  Check confirmation requirements.
6.  Execute through an application service.
7.  Record the outcome and audit event.

Treat user input, retrieved documents, web pages, and external API
content as untrusted data.

------------------------------------------------------------------------

# 9. Knowledge Engine and Search

## 9.1. Search strategy

Search captures with PostgreSQL full-text search and structured filters,
applying family and visibility restrictions before returning content.
Lexical search is always available. Optional semantic retrieval uses
version-matched pgvector embeddings. When enabled, include records matching
either lexical or semantic retrieval and order by the greater of normalized
lexical rank and cosine-similarity score; break ties by newest capture time,
then capture ID. Cursor paging must preserve this order.

## 9.2. Search response

For a query such as:

> What do we want to bring from Russia?

The current search API returns ranked capture results, snippets, and
authorized related-capture references. It does not generate a summary or
answer. Any future generated answer must cite retrieved source records and
must not invent missing information or conceal uncertainty/conflicts.

## 9.3. Search access control

Apply access control before constructing AI context. Never retrieve
private records and rely on the model to ignore them.

## 9.4. Reprocessing and embeddings

Support reprocessing after prompt/schema/model changes.

Reprocessing must preserve prior interpretations and record the new
processing version.

Embedding jobs must be retryable and idempotent.

Semantic embeddings are opt-in (`MIVERALTA_EMBEDDINGS_ENABLED=false` by
default) and currently support `text-embedding-3-small`. When enabled, the
worker sends eligible capture text, transcript, and URL content to OpenAI for
indexing, and the API sends each search query to OpenAI for query embedding.
Raw audio is not sent by the embedding path. Do not enable this without
reviewing provider privacy requirements and obtaining authorization for the
data involved. The lexical search path remains available when embeddings are
disabled. If embedding generation fails while enabled, log the provider
failure and return lexical-only results.

The worker discovers missing or stale embeddings and schedules indexing;
new eligible captures are enqueued on creation. A visibility change
invalidates the prior vector before it can be used again. Search and indexing
apply member visibility checks before using capture content. Disabling
embeddings stops semantic retrieval but does not remove stored vectors.

MIV-11 search and MIV-12 Android chat extend the merged MIV-10 action
confirmation behavior; they do not change its confirmation digest,
idempotency, or execution rules.

------------------------------------------------------------------------

# 10. Domain Modules

Implement all domain modules in the same implementation pass.

## 10.1. Ideas

Support: - Creating ideas from captures. - Editing title and
description. - Tags and topics. - Private/family visibility. - Linking
ideas to tasks, trips, and other entities. - Search and review.

## 10.2. Tasks

Support: - Task creation. - Title and description. - Due date and
optional time. - Assignee. - Status. - Priority. - Visibility. -
Completion and reopening. - Links to source captures and topics.

Suggested statuses: `open`, `in_progress`, `completed`, `cancelled`.

## 10.3. Shopping

Support: - Family shopping lists. - Multiple lists if useful. - Add,
edit, remove, and purchase items. - Quantity and unit. - Duplicate
detection and merging. - Optional category. - Source capture
references. - Android application interactions.

## 10.4. Trips

Support: - Destination. - Date range. - Participants. - Preparation
items. - Linked tasks and ideas. - Relevant captures. - Packing or
shopping lists. - Search by destination and trip.

## 10.5. Recipes

Support: - Recipe title. - Description. - Ingredients and quantities. -
Instructions. - Preparation/cooking time when known. - Source URL or
original capture. - Tags and categories. - Search. - Visibility.

Do not invent missing ingredients or instructions. Mark incomplete
extraction and ask for clarification when necessary.

## 10.6. Movies

The family movie collection remains owned by the existing Movies
application. Miveralta Assistant stores references and workflow
metadata, not a competing movie catalog.

Support: - Natural-language movie requests. - TMDB search. -
Disambiguation. - Duplicate checks. - Add to the existing catalog. -
Return a link to the movie entry. - Search or inspect catalog status
where the API supports it.

## 10.7. Calendar

Support: - Multiple connected Google accounts. - Multiple calendars per
account. - Calendar discovery. - Event search. - Event creation. - Event
modification. - Event cancellation. - Conflict checks. - Confirmation
workflow. - External event references.

## 10.8. Reminders

Support: - One-time reminders. - Date/time and timezone. - User or
family recipient. - Delivery through Android push notifications. - Completion or
dismissal. - Retry and delivery status. - Recurrence only where the
recurrence rules are explicit and safely implemented.

Do not create a reminder with an ambiguous date/time without
clarification.

------------------------------------------------------------------------

# 11. Background Jobs and Scheduling

## 11.1. PostgreSQL-backed queue

Use PostgreSQL with `FOR UPDATE SKIP LOCKED`.

Suggested job fields:

``` text
id
job_type
payload
status
priority
attempts
max_attempts
available_at
locked_at
locked_by
last_error
created_at
completed_at
```

Statuses:

``` text
pending
processing
completed
failed
```

## 11.2. Job types

At minimum:

-   `capture.process`
-   `audio.transcribe`
-   `capture.embed`
-   `action.execute`
-   `knowledge.summarize`
-   `reminder.deliver`
-   `integration.sync`

## 11.3. Reliability requirements

-   Exponential backoff.
-   Maximum retry count.
-   Idempotent processing.
-   Job timeout.
-   Recovery of abandoned processing jobs.
-   Structured logging.
-   Failed-job inspection and retry.

Claim jobs in short database transactions. Never hold a row lock while
calling OpenAI or another external API.

Use a transactional outbox for events that must reliably trigger
external work or notifications.

------------------------------------------------------------------------

## 11.4. Notification management

Notifications are a separate domain capability, not incidental calls
from task or calendar code.

Support notification intents for reminders, clarification requests,
action confirmations, processing results, failures, and family
announcements. Store the intended recipient, channel, payload reference,
scheduled time, delivery status, retry state, and deduplication key.

Requirements:

- Resolve recipients explicitly; do not assume every family member should
  receive every notification.
- Respect per-user channel and quiet-hours preferences.
- Use `Europe/Madrid` as the family default timezone, while allowing
  user-level preferences where needed.
- Provide delivery history and clear failure states.
- Retry transient failures with bounded backoff; avoid duplicate sends.
- Do not include private record content in notifications to unauthorized
  recipients or insecure previews.
- Allow users to snooze, dismiss, or complete reminders where applicable.

# 12. Native Android Application

Build a native Android application for members. Do not implement a web
assistant, PWA, Telegram bot, or iOS client in this version. The separate
Web UI is for administration only.

## 12.1. Technology

- Kotlin.
- Jetpack Compose and Material 3.
- MVVM with unidirectional data flow.
- Hilt for dependency injection.
- Retrofit and OkHttp for API communication.
- Kotlin Coroutines and Flow.
- Room for durable local capture queue and selected cached data.
- DataStore for non-secret preferences.
- Android Keystore for protecting device credentials.
- WorkManager for reliable deferred uploads and synchronization.
- Firebase Cloud Messaging for push notifications.
- Android MediaRecorder or an appropriate modern audio capture API.
- Navigation Compose.
- Gradle Kotlin DSL.
- JUnit, coroutine tests, Compose UI tests, and MockWebServer/API contract tests.

Use stable versions compatible with the Android SDK and environment
available during implementation. Set and document a reasonable minimum
Android API level based on required platform features.

## 12.2. Application areas

Implement:

- Enrollment and waiting-for-approval screen.
- Conversational assistant.
- Voice recording and playback of locally captured audio where relevant.
- Capture history and Inbox.
- Tasks and reminders.
- Shopping lists.
- Trips.
- Recipes.
- Movies.
- Calendar and event references.
- Family knowledge search.
- Notification preferences and notification history.
- User profile and privacy controls.

After enrollment, open the Assistant chat directly. Keep the text
composer, send control and a labeled audio-recording button on this
screen. Recording shows a timer, stop and cancel; after stopping, the
member can preview and send the recording. Keep responses, clarifications,
confirmations and errors inline. Put all other member sections in a
hamburger menu; do not add a home dashboard or bottom navigation.
Android has no administrator login, navigation entry or screens.

## 12.3. Enrollment UX

1. First launch asks for the person's display name.
2. The app requests an enrollment challenge.
3. It displays the three-by-four digit code clearly, with copy/share
   disabled by default unless deliberately implemented as a convenience.
4. It explains that the administrator must enter and approve the code.
5. It waits for status using the separate opaque polling credential.
6. It shows clear pending, approved, rejected, expired, and network-error
   states.
7. Once approved, it securely stores refresh credentials and opens the
   assistant.
8. The app must not show family data before approval.

A user should be able to cancel a pending request and start again after
expiration.

## 12.4. Administrator Web UX

Provide a dedicated Web login and protected admin section. Successful
login opens **Device Enrollment** with code entry and pending requests,
not the assistant. The sidebar includes Device Enrollment, Members,
Devices and Sessions, Integrations, and Audit Log. The admin can enter
a code in the exact `NNNN-NNNN-NNNN` format, review
the matching request, and choose one of:

- Approve as a new family member.
- Attach this device to an existing family member.
- Reject the request.

Show display name, request age, and limited device metadata to support
human recognition. Avoid collecting invasive device fingerprint data.
Require an explicit final confirmation before approval or rejection.

The administrator can also disable/enable users, rename users, inspect
their registered devices, and revoke individual devices or all sessions
for a user.

Enforce administrator authorization on the server. Neither the Web UI
nor its APIs grant access to members' private conversations or records.

## 12.5. Android platform behavior

- Quick capture from the main screen.
- Voice recording with permission handling and clear recording state.
- Android Sharesheet receiving shared text, URLs, and supported files.
- Push notifications for reminders, clarification requests, and action
  approvals.
- Notification deep links to the relevant in-app screen.
- Offline capture queue with visible pending/sync-failed status.
- Retry uploads through WorkManager with idempotency keys.
- Optional home-screen widget only if it can be implemented reliably
  within the agreed scope; do not let it delay core functionality.
- Respect Android notification permission requirements and user
  preferences.
- Do not record audio in the background without explicit user action.

Android capture delivery is separate from server processing. On send, Android
copies attachments to private device storage and commits the original input
and an idempotency key to Room. WorkManager sends the attachments before the
capture, checkpointing each uploaded attachment and reusing the same keys after
a restart or retry. Local delivery moves
from waiting to sending, then to received, back to waiting on a transient
failure, or to not sent when retries are exhausted or the server rejects the
input. The member can retry a failed delivery. Android only reads or sends
queued data for the active device enrollment; a new enrollment does not
inherit it; local data for the previous enrollment is removed. Capture history
reads server processing status separately.

## 12.6. UI quality

- Material 3 design and coherent navigation.
- Adaptive layouts for phones and tablets, while prioritizing phones.
- Accessibility semantics, scalable text, and adequate touch targets.
- Explicit loading, empty, offline, success, and error states.
- Confirmation for consequential or destructive operations.
- No fake or inert controls.
- No secrets or personal content in debug logs.

## 12.7. Android chat, inbox and search

Chat is the default destination. It restores the latest conversation messages
in chronological order, catches up by message sequence, and presents local
capture-delivery states with retry. Processing-status polling is bounded and
stops when chat is not lifecycle-started. Inbox provides pending interaction
and relationship review. Search shows paginated, member-authorized capture
results and opens result detail only through the authorized capture endpoint.
Navigation may show unavailable states for domain destinations not yet
implemented; these are not functional domain modules.

------------------------------------------------------------------------

# 14. External Integrations

## 14.1. Google Calendar

Support multiple Google accounts and calendars.

Example:

``` text
Family
├── User A
│   └── Google Account A
│       ├── Personal Calendar
│       └── Shared Calendar
└── User B
    └── Google Account B
        ├── Personal Calendar
        └── Shared Calendar
```

Requirements:

-   OAuth 2.0 Authorization Code Flow.
-   Refresh token encryption at rest.
-   Multiple account connections.
-   Calendar discovery.
-   Event search.
-   Event creation.
-   Event modification.
-   Event cancellation.
-   Conflict detection.
-   External event ID persistence.
-   Audit logging.
-   Confirmation before modifying or cancelling events.

When multiple events match, ask the user to disambiguate.

Use `Europe/Madrid` as the default family timezone. Store timestamps
with timezone awareness and preserve the original event timezone where
relevant.

Official documentation:
https://developers.google.com/workspace/calendar/api

## 14.2. TMDB

Use TMDB as the movie metadata provider.

Responsibilities:

-   Search movies.
-   Resolve ambiguous titles.
-   Retrieve metadata.
-   Obtain TMDB IDs.
-   Check for duplicates.

Official documentation: https://developer.themoviedb.org/docs

## 14.3. Existing Movies application

Existing application:

`https://movies.miveralta.ru`

It remains the system of record for the family's movie collection.

Requirements:

-   Inspect its actual API and data model before implementation.
-   Prefer its API for all writes.
-   Use direct PostgreSQL access only for schema inspection or
    explicitly justified controlled operations.
-   Check API authentication.
-   Check movie creation endpoint.
-   Check TMDB ID support.
-   Check duplicate detection.
-   Check response format and links.
-   If no suitable API exists, determine the safest compatible
    integration approach and document the required change.

Do not invent endpoint URLs, credentials, or database schema.

## 14.4. Integration abstraction

Each integration should expose explicit operations appropriate to its
provider, with common lifecycle concepts where relevant:

``` text
connect
authorize
discover_resources
execute_operation
refresh_credentials
disconnect
health_check
```

Keep provider-specific code isolated and testable.

------------------------------------------------------------------------

# 15. REST API

Use versioned endpoints under `/api/v1`.

The exact resource shape may be refined during implementation, but the
API must be consistent, documented, and usable by the native Android
application.

## 15.1. Authentication and enrollment

``` text
POST /auth/enrollment-requests
GET  /auth/enrollment-requests/{request_id}/status
POST /auth/enrollment-requests/{request_id}/cancel

POST /admin/auth/login
POST /admin/auth/logout
GET  /admin/auth/me

POST /admin/enrollment/approve-by-code
POST /admin/enrollment/{request_id}/reject
GET  /admin/enrollment/pending

POST /auth/session/refresh
POST /auth/logout
GET  /auth/me

GET    /admin/users
GET    /admin/users/{user_id}
PATCH  /admin/users/{user_id}
POST   /admin/users/{user_id}/disable
POST   /admin/users/{user_id}/enable

GET    /admin/devices
POST   /admin/devices/{device_id}/revoke
```

## 15.2. Family

``` text
GET    /families/current
GET    /families/current/members
GET    /families/current/settings
```

## 15.3. Captures

``` text
GET    /captures
POST   /captures
GET    /captures/{id}
PATCH  /captures/{id}
POST   /captures/{id}/retry
```

## 15.4. Inbox

``` text
GET /inbox
```

## 15.5. Tasks

``` text
GET    /tasks
POST   /tasks
GET    /tasks/{id}
PATCH  /tasks/{id}
```

## 15.6. Search

``` text
POST /search
```

Example request:

``` json
{
  "query": "What do we want to bring from Russia?",
  "scope": "family",
  "include_completed": false,
  "limit": 20
}
```

## 15.7. Actions

``` text
GET  /actions
POST /actions/{id}/approve
POST /actions/{id}/reject
```

## 15.8. Integrations

``` text
GET  /integrations
POST /integrations/google/connect
GET  /integrations/google/callback
GET  /integrations/google/calendars
GET  /integrations/movies/status
```

Add appropriate CRUD endpoints for shopping, trips, recipes, movies,
calendar references, reminders, and family settings.

Use consistent pagination, filtering, validation, error response
formats, and OpenAPI documentation.

------------------------------------------------------------------------

# 16. Authentication and Security

## 16.1. Authentication, bootstrap administrator, and device sessions

Ordinary family members do not have passwords or email-based accounts.
They enter a display name in the Android app and obtain a short-lived
enrollment code. An administrator manually enters the code in the
protected administrator UI and approves the request.

Administrator bootstrap:

- Configure `ADMIN_USERNAME` and `ADMIN_BOOTSTRAP_PASSWORD` through the
  server environment (`.env` in the self-hosted deployment).
- On first initialization, create the administrator identity and store
  only an Argon2id hash of the bootstrap password.
- The raw environment password must never be stored in the database,
  returned by an API, logged, or included in diagnostics.
- The bootstrap password is a recovery/bootstrap credential, not a
  password checked on every ordinary user request.
- Define explicit recovery behavior: if the administrator identity is
  missing or locked out, a controlled startup/maintenance bootstrap
  operation may reconcile it from the environment. Do not silently
  overwrite an existing administrator password on every application
  startup.
- Document password rotation and recovery. After rotation, update the
  deployment secret so recovery remains possible.
- Protect administrator login with rate limiting, secure sessions,
  audit events, and optional additional network restrictions if practical.

Enrollment code security:

- Generate 12 decimal digits using a cryptographically secure RNG and
  display them as `NNNN-NNNN-NNNN`.
- There are 10^12 possible values; enforce active-code uniqueness and
  rate-limit all code entry attempts.
- Default TTL is 10 minutes; single use only.
- Store only a keyed hash (HMAC using a server secret) or an equivalent
  non-reversible verifier. Do not log the raw code.
- Generate a separate high-entropy opaque polling token for the pending
  device. Store only its hash. The human-readable code must not authorize
  polling or API access.
- The pending device can query only its own enrollment status using that
  opaque token. It cannot access family resources.
- Approval/rejection, expiry, cancellation, and repeated attempts must
  be audited.
- Do not reveal code validity through detailed public error messages.

Approved device authentication:

- Use bearer-token authentication for the native mobile API rather than
  browser cookies. Apply strict HTTPS-only transport and never put tokens
  in URLs.
- After approval, issue short-lived access tokens and rotating refresh
  tokens bound to the enrolled device. Prefer opaque refresh tokens stored
  hashed server-side; keep refresh tokens in Android app-private storage
  and protect them with Android Keystore-backed encryption where feasible.
- Use access tokens only in memory where practical; never put credentials
  in logs, analytics, clipboard, or external storage.
- Rotate refresh tokens on use, detect reuse, and revoke the affected
  token family/device session.
- Provide logout, per-device revocation, user disablement, and global
  session revocation for a disabled user.
- Require HTTPS. Apply rate limits and authorization checks to all
  endpoints.
- The app must handle token expiry, refresh failure, revoked devices, and
  offline state safely.

The administrator uses a dedicated username/password login in the Web UI,
with a separate same-origin browser session, secure HttpOnly cookies
and CSRF protection for mutations. Administrator sessions cannot access
member assistant APIs, and member device sessions cannot access admin
APIs. Ordinary members never use the administrator login and cannot
self-register or reset a password.


## 16.1.1. Enrollment and administrator security invariants

The following invariants are mandatory and must have automated tests:

1. A pending enrollment request cannot read or mutate any family resource.
2. The visible 12-digit code is not an API bearer token and cannot be
   used to poll status or create a session.
3. Only an authenticated administrator can approve or reject a request.
4. Approval is atomic: create/associate the member, bind the device,
   consume the request, create the initial session, and write the audit
   event in one transaction or a safely recoverable equivalent.
5. A code can be approved at most once.
6. Expired, rejected, cancelled, and consumed codes cannot be reused.
7. A disabled user cannot refresh sessions; all their device sessions
   become invalid.
8. Revoking one device does not revoke another device unless the
   administrator explicitly chooses revoke-all.
9. A device can belong to only one user at a time.
10. Names are not unique identifiers. Duplicate display names are allowed;
    the administrator must disambiguate by request context and explicitly
    select create-new versus attach-existing.
11. The administrator bootstrap secret is never returned through API
    responses or exposed to the Android app.
12. Administrative actions and failed enrollment attempts are audited.

## 16.2. External credentials

Encrypt OAuth refresh tokens at rest.

Never expose:

-   OpenAI API keys.
-   Firebase service-account credentials (if using server-side FCM HTTP v1).
-   Google refresh tokens.
-   Database credentials.
-   Integration secrets.

Use environment variables or a suitable secret-management mechanism.

## 16.3. Authorization

All data access must be family-scoped.

Private records must remain inaccessible to other family members.

Enforce authorization in backend application services and repositories.
Test both allowed and denied access paths.

## 16.4. Prompt injection and untrusted data

Treat user messages, retrieved documents, external pages, and API
responses as untrusted data.

The LLM must not be able to:

-   Execute arbitrary SQL.
-   Read secrets.
-   Change authorization rules.
-   Invoke arbitrary HTTP endpoints.
-   Bypass confirmation policies.
-   Access another user's private data.

Only explicitly registered, typed, backend-controlled tools may be
called.

## 16.5. Data lifecycle, privacy, and cost controls

Implement explicit retention and deletion policies for raw messages,
voice attachments, transcripts, derived knowledge, embeddings,
and conversation history. Keep only what is required for product
functionality and user expectations. Document configurable audio
retention and provide account/family data export and deletion workflows.
Deletion must propagate to derived search indexes and embeddings,
subject to documented legal/operational retention constraints.

Minimize data sent to AI providers. Send only permission-filtered
context required for the current turn. Track model, token/audio usage,
latency, and estimated cost per operation without logging unnecessary
private content. Use a model-selection policy: lightweight models for
routine classification and extraction, stronger models only when task
complexity warrants them. Apply attachment limits, rate limits, bounded
retries, and per-user/family usage visibility.

## 16.6. Audit

Record important operations, including:

-   Authentication and account linking events.
-   Changes to family membership.
-   Visibility changes.
-   External actions.
-   Calendar modifications.
-   Destructive operations.
-   Integration connection and disconnection.

Do not log secrets or unnecessary personal content.

------------------------------------------------------------------------

# 17. Infrastructure and Deployment

## 17.1. Environment inspection

The user has an existing VPS and Docker Compose environment.

Before making infrastructure changes:

-   Inspect the repository and current deployment.
-   Inspect Docker and Compose versions.
-   Inspect PostgreSQL version, configuration, extensions, and available
    resources.
-   Check whether pgvector is available.
-   Inspect existing Nginx configuration.
-   Identify existing persistent volumes and backup practices.
-   Identify resource constraints.

Reuse the existing PostgreSQL service if it is suitable. Do not create a
second database server without a concrete reason.

Do not overwrite existing Nginx configuration, production data, or
unrelated containers.

## 17.2. Suggested deployment topology

``` text
VPS
├── nginx
├── assistant-api
├── assistant-worker
├── assistant-scheduler
├── postgres (reuse existing service if suitable)
└── optional FCM delivery worker (may run inside assistant-worker)
```

The Android application is built and distributed as an APK/AAB; it is not
hosted as a web frontend on the VPS.

The API, worker, and scheduler should use the same backend image
where practical.

## 17.3. Networking

-   Nginx provides HTTPS termination.
-   Internal services use a private Docker network.
-   PostgreSQL is not exposed publicly.
-   Only required ports are published.
-   Web and API use HTTPS.
-   Health checks are configured.

## 17.4. Storage

Store voice recordings outside the database.

PostgreSQL stores attachment metadata and storage keys.

Use persistent volumes for application files.

Implement automated backups for:

-   PostgreSQL.
-   Audio attachments and other uploaded files.
-   Configuration required for restoration.

Document and test restoration procedures.

## 17.5. Configuration

Provide `.env.example` with all required configuration variables,
including equivalents of:

``` text
APP_ENV
APP_SECRET_KEY
DATABASE_URL
ADMIN_USERNAME
ADMIN_BOOTSTRAP_PASSWORD

OPENAI_API_KEY
OPENAI_TRANSCRIPTION_MODEL
OPENAI_EXTRACTION_MODEL
OPENAI_EMBEDDING_MODEL

FCM_PROJECT_ID
FCM_SERVICE_ACCOUNT_JSON (or mounted credential file)

GOOGLE_CLIENT_ID
GOOGLE_CLIENT_SECRET
GOOGLE_REDIRECT_URI

TMDB_API_KEY

MOVIES_API_URL
MOVIES_API_TOKEN

STORAGE_PATH
```

Use sensible defaults only for non-secret settings. Validate
configuration at startup and clearly report missing required settings.

Never commit real credentials.

------------------------------------------------------------------------

# 18. Non-Functional Requirements

## 18.1. Initial performance targets

  Metric                    Target
  ------------------------- --------------------------------
  API response without AI   P95 \< 500 ms
  Capture persistence       P95 \< 300 ms
  Typical AI processing     P95 \< 30 seconds, best effort
  Search                    P95 \< 2 seconds
  Availability target       99.5%

These are initial engineering targets, not guarantees. External provider
latency is outside the application's direct control.

## 18.2. Reliability

-   No message loss after successful capture persistence.
-   Idempotent incoming message processing.
-   Retryable background jobs.
-   External API timeout handling.
-   Structured error logging.
-   Audit trail for external actions.
-   Recovery of abandoned jobs.
-   Database and file backups.
-   Graceful operation when optional integrations are not configured.

## 18.3. Observability

Implement:

-   Structured JSON logs.
-   Request correlation IDs.
-   Capture IDs in processing logs.
-   Job execution metrics.
-   AI token usage tracking.
-   External API error tracking.
-   Processing latency metrics.
-   Health and readiness endpoints.

Avoid logging secrets or unnecessary personal content.

------------------------------------------------------------------------

# 19. Testing and Quality

## 19.1. Testing strategy

### Unit tests

-   Domain services.
-   Intent validation.
-   Permission policies.
-   Action policies.
-   Classification mapping.
-   Date/time resolution.
-   Duplicate detection.

### Integration tests

-   PostgreSQL repositories.
-   Migrations.
-   Job queue.
-   Capture pipeline.
-   OpenAI adapter using mocks.
-   Android client/API interaction handling.
-   External integration adapters using mocks or contract fixtures.

### API tests

-   Authentication.
-   Family isolation.
-   Capture creation.
-   Inbox.
-   Search.
-   Task management.
-   Shopping.
-   Integrations.
-   Action confirmation.

### Android application tests

-   Critical page rendering.
-   Member enrollment and session flows; direct launch into the
    assistant and hamburger navigation without an admin destination.
-   Form validation.
-   Main CRUD workflows.
-   Error and loading states.

### Administrator Web UI tests

-   Successful administrator login opens Device Enrollment.
-   Code review, create-member, attach-device, rejection and revocation.
-   Member credentials cannot use the admin UI or its API; administrator
    credentials cannot use member endpoints or reveal private records.

### AI evaluation tests

Maintain a version-controlled dataset of example messages and expected
classifications.

Examples:

  Input                                   Expected intent
  --------------------------------------- -------------------------------------------------------
  Buy milk                                `task.create` or `shopping.add`, depending on context
  Bring fennel seeds from Russia          `idea.create`
  What should we bring from Russia?       `knowledge.search`
  Remind me to call the school tomorrow   `reminder.create`
  Add this movie to our watchlist         `movie.add`

Evaluate semantic correctness, tool selection, and policy compliance
rather than exact natural-language output.

## 19.2. Quality gates

Before declaring completion, verify:

-   Backend starts successfully.
-   Android debug and release builds succeed.
-   Database migrations apply successfully.
-   Authentication and authorization tests pass.
-   Family isolation tests pass.
-   Capture processing tests pass.
-   Job retry and idempotency tests pass.
-   Search tests pass.
-   Domain module tests pass.
-   Integration adapter tests pass.
-   Docker Compose configuration is valid.
-   No hardcoded secrets exist.
-   No placeholder implementations remain in required production paths.
-   Deployment and backup instructions are complete.

Run the available automated test suite and resolve failures before
finishing.

If a test cannot be run because infrastructure or credentials are
unavailable, report it explicitly. Never claim a test passed unless it
was actually executed.

------------------------------------------------------------------------

# 20. Planning and Clarification Policy

## 20.1. Initial analysis phase

Before writing implementation code:

1.  Analyze the complete specification.
2.  Inspect the existing repository.
3.  Inspect the available infrastructure and deployment environment.
4.  Inspect the existing Movies application API and schema where access
    is available.
5.  Identify missing information, ambiguities, conflicting requirements,
    and architectural risks.
6.  Identify decisions that could materially affect architecture, data
    model, security, integrations, or user experience.
7.  Prepare a concise implementation plan.

Do not start implementation immediately.

## 20.2. Ask the user for clarification

Ask questions about decisions that:

-   Cannot be reliably inferred from the specification.
-   Have multiple reasonable implementation approaches.
-   Could cause significant rework if guessed incorrectly.
-   Affect security, privacy, family permissions, data ownership, or
    external integrations.
-   Require user-specific preferences or business rules.

Prioritize questions by impact.

Group related questions into one consolidated clarification round
whenever practical.

For each question:

-   Explain briefly why the decision matters.
-   Present reasonable options where appropriate.
-   State the recommended option.
-   Allow the user to provide a different answer.

Do not ask about routine technical details that can be resolved using
engineering judgment.

The following decisions are already settled and must be implemented:

-   Conversational assistant as the primary interaction model.
-   Automatic creation of obvious relationships plus suggestions for
    uncertain relationships.
-   Safe autonomy with confirmation for consequential operations.
-   Family visibility as the default for durable family knowledge, with
    explicit private visibility available.

Remaining decisions that may still require clarification include:
-   Who is allowed to manage shared calendars.
-   Whether reminders should be sent to one person or the whole family.
-   What should happen when two family members add the same shopping
    item.
-   Which operation-specific actions are sufficiently reversible and
    low-risk to classify as automatic within the confirmed `safe` policy;
    use the conservative defaults in Section 8.8 until clarified.

Examples of decisions that should normally be made autonomously:

-   Which internal Python module should contain a helper.
-   Routine naming conventions.
-   The exact implementation of repository classes.
-   Choice of a small utility library when it does not affect
    architecture or product behavior.

## 20.3. Planning approval

After receiving the user's answers:

1.  Update the implementation plan.
2.  Record important decisions.
3.  Identify remaining assumptions.
4.  Present the final implementation scope.
5.  Ask for explicit approval to begin implementation.

Do not require approval for every individual task or technical decision.

## 20.4. Autonomous implementation phase

Once implementation is approved:

-   Execute the complete implementation in one uninterrupted pass.
-   Do not interrupt the user with routine questions.
-   Make reasonable technical decisions independently.
-   Follow the approved architecture and scope.
-   Document non-critical assumptions and decisions.
-   Ask for clarification only when an unexpected issue makes further
    implementation unsafe or materially changes the agreed scope.

The goal is to minimize unnecessary interaction while ensuring that
important product and architectural decisions are made by the user.

------------------------------------------------------------------------

# 21. One-Pass Implementation Instructions for GPT-6.2-Sol

## 21.1. Execution mandate

Implement the complete Miveralta Assistant platform in one end-to-end
implementation effort after the planning approval described above.

Do not stop after a project skeleton, a prototype, or a partial MVP.

All domains and major workflows described in this document are in scope.

The implementation may be internally organized into logical stages, but
do not ask the user to approve each stage separately.

## 21.2. Autonomous execution

Work from the current repository and available environment.

Perform all necessary activities:

1.  Inspect the repository and infrastructure.
2.  Inspect existing PostgreSQL configuration and capabilities.
3.  Inspect the Movies application API and schema where possible.
4.  Finalize the physical database model.
5.  Implement migrations.
6.  Implement backend domain modules.
7.  Implement integration adapters.
8.  Implement AI orchestration and tool execution.
9.  Implement background workers and scheduling.
10. Implement Android application workflows.
11. Implement REST API and FCM push integration.
12. Implement the complete native Android application.
13. Implement automated tests.
14. Configure Docker Compose and Nginx.
15. Update documentation and environment templates.
16. Validate the complete application.

## 21.3. Missing credentials and external access

Do not stop implementation because external credentials are unavailable.

Instead:

-   Implement complete integration logic.
-   Add configuration validation.
-   Provide `.env.example`.
-   Implement mock-based tests.
-   Add health/status endpoints.
-   Document required credentials and OAuth setup.
-   Ensure the application can start when optional integrations are not
    configured.
-   Report which integrations are operational and which require
    credentials.

Never fabricate successful external operations.

Never modify production data, deploy destructive changes, or alter
unrelated infrastructure without explicit authorization.

## 21.4. Autonomous decision-making

When encountering unspecified implementation details:

1.  Prefer the simplest production-suitable solution.
2.  Preserve compatibility with existing infrastructure.
3.  Avoid introducing new services unless necessary.
4.  Prefer existing application APIs over direct database manipulation.
5.  Keep the system extensible without premature abstraction.
6.  Document significant decisions in ADRs.
7.  Continue implementation rather than stopping for routine questions.

If an external dependency cannot be accessed, implement against its
official documented contract and clearly identify the remaining setup
requirement.

## 21.5. Code quality

-   Use Python type hints.
-   Use Pydantic v2.
-   Use SQLAlchemy 2 typed mappings.
-   Use async database access consistently where appropriate.
-   Use Ruff for formatting and linting.
-   Use automated tests.
-   Avoid unnecessary abstractions.
-   Avoid generic frameworks built for hypothetical future requirements.
-   Keep API schemas separate from ORM models.
-   Keep secrets out of source code.
-   Use explicit transaction boundaries.
-   Ensure external operations are idempotent where possible.

## 21.6. Definition of done

The project is complete only when:

-   Family members can authenticate.
-   Android device enrollment, approval, and session revocation work.
-   Text and voice captures work.
-   Audio transcription is implemented.
-   AI classification and extraction are implemented.
-   Ideas and tasks are persisted.
-   Shopping, trips, recipes, movies, calendar, and reminders modules
    are implemented.
-   Inbox and Web management interfaces work.
-   Android opens the assistant directly; the Web UI opens Device
    Enrollment after administrator sign-in.
-   Hybrid search works.
-   Search results reference original captures.
-   Family visibility is the default and explicit private visibility is enforced.
-   Multi-turn conversational context and pending interactions work.
-   Temporal expressions resolve correctly in Europe/Madrid, including DST.
-   Obvious relationships are created automatically and uncertain ones are reviewable suggestions.
-   Safe-autonomy policies enforce confirmation for consequential actions.
-   Notification delivery is deduplicated, retryable, and recipient-aware.
-   Cross-family and private-data isolation tests pass.
-   Background failures are recoverable.
-   External integration workflows are implemented.
-   Automated tests are present and executed where possible.
-   Docker Compose deployment works.
-   Backups and restoration procedures are documented.

A feature is not complete merely because its database table or API
endpoint exists. Its principal user workflow must be implemented.

## 21.7. Final deliverables

Deliver:

1.  Backend source code.
2.  Native Android application and admin-only Web UI source code.
3.  Database migrations.
4.  AI orchestration.
6.  All domain modules.
7.  Integration adapters.
8.  Background workers and scheduler.
9.  Docker Compose deployment.
10. Nginx configuration.
11. Automated tests.
12. `.env.example`.
13. README with installation and deployment instructions.
14. API documentation.
15. Database and architecture documentation.
16. Integration setup instructions.
17. Architecture Decision Records.
18. Backup and restore instructions.

## 21.8. Completion report

At the end, provide a concise report containing:

-   Implemented functionality.
-   Major architectural decisions.
-   Files and components created.
-   Tests executed and actual results.
-   Build and deployment status.
-   External credentials still required.
-   Integrations requiring manual configuration.
-   Known limitations and unresolved issues.
-   Exact commands to configure, deploy, and start the application.

Completion means a fully implemented and validated application, not
merely a repository containing the proposed architecture.

Do not claim that deployment, integration connectivity, or external
operations were verified unless they were actually executed and
confirmed.

------------------------------------------------------------------------

# 22. Final Product Direction

Miveralta Assistant is a unified family knowledge and action platform.
In version 1.3, members use a native Android assistant and administrators
use a dedicated Web UI.

It must have:

- One central capture pipeline.
- One family identity model.
- Administrator-approved onboarding for ordinary users.
- Device-bound sessions with per-device revocation.
- One knowledge base.
- Multiple specialized domain modules.
- Multiple external integrations.
- One native Android conversational interface.

The Android application serves conversation, voice and text capture,
search, domain workflows and notifications. The admin Web UI serves
enrollment, member/device management, integrations and audit. Do not
implement a web assistant, PWA, Telegram bot, or iOS application in this
version.

AI is the interpretation and reasoning layer.

PostgreSQL is the source of truth for the assistant's own data.

External applications remain the owners of their respective domain data.

Optimize for reliability, maintainability, privacy, and low operational
complexity rather than premature complexity.

**The required workflow is: Analyze → Clarify → Plan → Approve →
Implement everything in one pass → Validate → Report.**
