# Miveralta Assistant API contract (v1)

The contract is **code-first**: Pydantic models in `backend/app/api/v1/schemas/` and routes in
`backend/app/api/v1/{member,admin}.py` generate [`openapi.json`](openapi.json). Routes that a
later ticket has not implemented yet return `501` with code `not_implemented`.

| Check | Where | What fails |
| --- | --- | --- |
| Snapshot | `backend/tests/test_contracts.py` | `openapi.json` differs from the code. Regenerate with `cd backend && poetry run python -m scripts.export_openapi`. |
| Fixtures (backend) | same | A step in `fixtures/*.json` does not validate against its Pydantic model. |
| Fixtures (Android) | `android/app/src/test/.../ContractFixturesTest.kt` | A member-side step does not decode strictly into a Kotlin model, or the model is missing. |
| Security split | same backend file | An admin route accepts device tokens, or a member route accepts the admin cookie. |

Every wire model rejects unknown fields (`extra="forbid"`; strict Kotlin decoding in tests). The
Android network client decodes leniently, so a field the backend adds does not break shipped apps.
Adding an enum value, removing a field or making a field required is a **breaking** change. It
needs a new path version or a coordinated Android release.

## Conventions

- **Base path:** `/api/v1`. Admin routes live under `/api/v1/admin`.
- **JSON:** `snake_case` field names. Unions are tagged by a `type` field (`ActionResult`,
  `ResolveRequest`, `ApprovalDecision`).
- **Identifiers:** UUIDs serialized as strings. The server generates UUIDv7, which sorts by time,
  but clients must treat IDs as opaque.
- **Time:** RFC 3339 instants in UTC (`…Z`). When local intent matters, the IANA zone is returned
  explicitly, e.g. `FamilySummary.timezone`, and later calendar and reminder records. The backend
  clock is authoritative.
- **Errors:** every non-2xx response is `{"error": {"code", "message", "request_id", "details?"}}`.
  - `code` is a stable `ErrorCode`, and clients localize by `code`.
  - `message` is English text for diagnostics.
  - `request_id` echoes `X-Request-ID`.
- **Pagination:** `?cursor=&limit=` (1–100, default 50) returns `{"items": [...], "next_cursor"}`.
  Cursors are opaque.
  - Conversation messages page newest first.
  - `after_seq=N` returns messages with `seq > N` in ascending order, so the app can catch up.
- **Idempotency:** every create or retry mutation from the app requires `Idempotency-Key: <uuid>`.
  - Replaying a key returns the original result (`POST /captures` answers `200` instead of `202`).
  - Reusing a key with a different body fails with `409 idempotency_key_reused`.
  - The offline queue stores the key with the queued item.

## Actors and credentials

| Actor | Credential | Can reach |
| --- | --- | --- |
| Pending device | `EnrollmentPollToken` bearer (opaque; only its hash is stored) | Status and cancel of its own request. Nothing else. |
| Enrolled device (member) | `DeviceBearer` short-lived access token; refresh token rotates on every use | Member routes, scoped to its user and family. |
| Administrator (Web) | `AdminSession` HttpOnly cookie, plus `X-CSRF-Token` on mutations | `/api/v1/admin/*` only. |

Credential rules:
- The 12-digit enrollment code is shown to people and is never a credential.
- An approved enrollment returns its `DeviceSession` exactly once. The polling token is spent after
  that.
- Reusing a refresh token revokes that device session (`session_revoked`).
- An admin session cannot call member routes, and a device token cannot call admin routes.
- Administration grants no access to members' conversations or private records.

Enrollment and session semantics (MIV-04):
- **Replay.** Repeating `POST /auth/enrollment-requests` with the same `Idempotency-Key` and body
  while the request is pending returns the same `request_id` with a **new** code and polling token.
  Raw values are never stored, so the earlier code and token stop working. A different body returns
  `409 idempotency_key_reused`; a key whose request is closed returns `409 enrollment_unavailable`.
- **Delivery.** Approval creates the member and device in one transaction. Tokens are minted on the
  first status poll after approval; after that poll, the polling token returns `401`.
- **Expired access token** returns `401 unauthorized`: refresh once and retry.
  **Revoked device, disabled member, or refresh-token reuse** returns `401 session_revoked`: forget
  the credentials and enroll again. Disabling a member revokes all their devices, and re-enabling
  does not restore them. `POST /auth/logout` revokes the calling device.
- **Admin enrollment errors.** An unknown, expired, or closed code returns `404` (lookup) or
  `409` (approve/reject) `enrollment_unavailable`. An unknown member for `attach_device` returns
  `404`; a disabled one returns `409 conflict`. Repeated wrong codes and failed logins are
  rate-limited (`429 rate_limited` with `Retry-After`) and audited.

## Privacy and ownership

- Every family-scoped record has `family_id`, `created_by`, `visibility` (`family` or `private`)
  and, where the domain needs them, `owner_id` and `assignee_id`. The three roles are distinct:
  - `created_by` is provenance: who created the record. It never changes.
  - `owner_id` is accountability: who controls edits, visibility and deletion.
  - `assignee_id` is who is expected to act. Assignment does not grant access to other private
    records.
- A private record is visible only to its owner, except that a task is also visible to its specific
  active assignee. Authorization is enforced in backend services and repositories, never by client
  filtering or model output.
- Anything that points to another record (`RecordRef`, search citations, notification deep links)
  is filtered by authorization before it is returned. Guessed IDs return `404`, not `403`.
- `Capture.original` is immutable: `PATCH /captures/{id}` accepts only `visibility`. Corrections
  create new interpretations or records. Deletion follows the retention policy.

### Backend retrieval boundary

Member content routes derive `MemberContent` from an authenticated Android session. Missing or
invalid credentials, administrator cookies, and revoked devices cannot enter those routes. Where
records are stored, apply `ContentAccess.visible()` to the SQL query before reading payloads or
paginating; use `owned()` where the operation requires owner control. Pass the actual owner column
when one exists (`NULL` denies private access). Pass the creator column only for domains that
explicitly define the creator as the owner and have no separate owner field. Use `record_or_404()`
on the result of a scoped single-record lookup.

- **Jobs, assistant context and actions:** derive scope from the server-stored initiating member and
  family, never from model output or client-supplied actor fields. Queries recheck current active
  membership. Reauthorize action targets and apply action-specific permissions at execution.
- **Attachments and deep links:** authorize the record that controls access before opening a file,
  exposing a preview, or resolving a deep link. A file key, link, or record ID grants no access.
- **Search, citations and provider projections:** authorize both the containing record and every
  referenced target; omit inaccessible references and derived fields. A local projection does not
  grant provider access or override the source's current permissions.

Captures, attachments, and the capture worker apply this policy. An uploaded attachment is
private until linked to a capture and then follows that capture's current visibility. An
attachment can be linked to one capture, only by its uploader. Shared capture responses omit
the owner's private conversation ID (`conversation_id: null` for other members).

## Asynchronous state and recovery

Lifecycle of a capture:
1. `POST /captures` stores the capture and enqueues its job, then answers `202` with
   `status=received`.
2. The worker moves it through `processing`, then to `processed`, `needs_review` or `failed`.
3. A `failed` capture is never deleted. Its `failure.retryable` flag drives
   `POST /captures/{id}/retry`.

Original captures default to `private` until explicitly shared. Capture create, attachment upload,
and retry accept a member-scoped idempotency key; a repeated create returns `200` without
enqueuing another run. Attachment uploads use multipart and reject oversized or unsupported
content. A retryable job attempt moves the run and capture back to `received` with bounded
backoff. A successful run stores a separate versioned result; MIV-06 records `needs_review`
until the interpretation path in MIV-08 is available.

Android status labels:

| Android label | Source of truth |
| --- | --- |
| On this device | Local queue only; no server ID yet. |
| Saved | `Capture` exists (any non-failed status) or a `saved` result. |
| Needs your input | `Interaction.status=pending`. |
| Done | `done` or `saved` result, or `ActionRecord.status=succeeded`. |
| Couldn't complete | `failed` result, or `Capture.status=failed`. |

After a restart or reconnect, the app does three things:
1. Replays each queued capture with its stored `Idempotency-Key`.
2. Calls `GET /conversations/{id}/messages?after_seq=<last seen>`.
3. Calls `GET /interactions?status=pending`.

## Pending interactions

An interaction is one of three types:
- `clarification`: free-text answer.
- `choice`: pick one option ID.
- `confirmation`: a `ProposedAction` with an exact summary, details and `action_digest`.

It belongs to the user and conversation that started it. It expires at `expires_at` and resolves
exactly once.

Resolving it:
- Call `POST /interactions/{id}/resolve` with `Idempotency-Key`.
- A confirmation must echo `action_digest`. If the action has changed, the backend returns
  `interaction_stale`.
- A second resolution with a different key returns `interaction_already_resolved`; an expired
  interaction returns `interaction_expired`.
- Confidence never replaces confirmation.

This replaces the spec's `POST /actions/{id}/approve|reject`. There is one resolve path, and
`GET /actions` is history only. Only Android resolves interactions; the admin Web UI cannot.

## Reminders and notifications

Member routes expose `/reminders`, reminder actions, notification preferences, device-token
registration and delivery history. Recipient defaults are explicit; `Just me` is owner-scoped.
Daily and weekly recurrence is bounded by the schema. Delivery history reports pending, sent,
suppressed, retrying or failed outcomes. FCM carries generic data-only content and an opaque
notification deep link; the authenticated API is authoritative for reminder details and actions.
Permission denial sends a null token and disables that device registration.

## Assistant recipe drafts

`/recipe-drafts` and its detail/update/retry/confirm routes are owner-scoped. Drafts remain private
until the member confirms the exact recipe payload and selected Kitchen visibility. A successful
save returns the Kitchen recipe reference; failed saves remain `not_saved` and retry with the same
confirmed payload and partner idempotency key. `/recipes/search` delegates search to the versioned
Family Kitchen v1 contract; Assistant does not mirror the partner catalog.

## Integrations

`IntegrationStatus` reports provider, scope (`user` or `family`), state and a human label.

- OAuth tokens, service credentials and API keys stay in the backend: encrypted at rest when they
  are stored, otherwise in environment configuration. They are never returned or logged.
- A personal Google connection belongs to one user and gives other members no access.
- Movies and Kitchen use dedicated service credentials per family scope, never shared bot secrets or
  direct database writes.

## Not yet in this contract

Each of these ships its typed contract and fixtures with its own ticket:
- Domain CRUD for movies and calendar.
- Google connect and callback.
