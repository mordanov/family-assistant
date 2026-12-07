# MIV-16/17/18/19 — Coordinated Integration Design

**Status:** Approved design, ready for implementation planning
**Date:** 2026-12-07
**Scope:** MIV-16, MIV-17, MIV-18, and MIV-19 from the v1.3 ticket plan.

## Goals and boundaries

Deliver reminders and recipe workflows in `family-assistant`, a scoped recipe API in
`family-kitchen-recipes`, and an idempotent TMDB add API in `movie-catalog`. The
applications remain the systems of record for their own data: Assistant owns
reminders and its private drafts, Family Kitchen owns recipes, and Movie Catalog
owns media. Cross-application writes use authenticated APIs; Assistant does not
write directly to either partner database.

The coordinated changes are three independently testable PRs:

| Repository | Tickets | Merge contract |
| --- | --- | --- |
| `family-assistant` | MIV-16 and MIV-18 | Consume versioned Kitchen and Movie Catalog fixtures; preserve honest retry/failure state. |
| `family-kitchen-recipes` | MIV-17 | Publish the versioned family/member-scoped recipe API and matching OpenAPI/fixtures. |
| `movie-catalog` | MIV-19 | Publish the authenticated safe-add API and canonical media link. |

MIV-18 is developed against the MIV-17 fixture, not a live Kitchen deployment.
The Kitchen contract is agreed before parallel implementation; PR descriptions
link the three changes. Do not merge or deploy these changes as part of this work.
MIV-20, the Assistant movie workflow, remains out of scope.

## MIV-16 — Reminders and notification delivery

### Ownership and records

Assistant stores reminders and notification intents. A reminder has an owner,
family, explicit recipient (`member` or `family`), local timezone, resolved UTC
due instant, lifecycle state, and optional recurrence. A family reminder fans
out only to active family members whose notification preferences and registered
devices make them eligible. When no recipient is named, default to **Family**;
a **Just me** choice is an explicit member recipient. Clarify only a
conflicting or explicitly ambiguous recipient. Private clarification/action
notifications remain actor-scoped.

Support one-time reminders and a deliberately bounded recurrence set: daily,
or weekly on selected weekdays, at a specified local time and IANA timezone.
Reject unsupported rules and ambiguous initial dates/times rather than
guessing. Use the existing temporal resolver for date interpretation. Preserve
wall-clock time across DST: on a spring-forward gap, deliver at the first valid
local instant after the gap; on a fall-back overlap, choose the earlier offset.
`Europe/Madrid` is the family default; user timezone and quiet-hour settings
override it. Quiet hours defer delivery to the next permitted time without
changing the reminder's due time.

Notification preferences are per member and include channel enablement and
quiet hours. Device registration stores the FCM token against the authenticated
device enrollment and records whether Android notification permission is
granted, denied, or unknown. Logout, device revocation, and invalid FCM tokens
must disable the corresponding registration. Missing FCM configuration or no
eligible devices is an explicit undelivered state, never a successful delivery.

### Delivery flow

1. The assistant proposes a reminder with a concrete local date/time, timezone,
   recipient, recurrence (if any), and safe preview. The member confirms the
   exact proposal; unclear recipient/time requires clarification.
2. The reminder, its next occurrence, and a deduplicated delivery intent are
   committed transactionally. The scheduler makes due work available to the
   existing PostgreSQL queue/outbox.
3. A leased worker claims the job in a short transaction, commits the lease,
   then calls FCM outside the database transaction. Transient errors use the
   queue's bounded retry/backoff/recovery behavior; permanent configuration or
   token errors are visible in history.
4. The Android notification carries an opaque notification/reference ID and
   generic text, not private record content. Opening it fetches content through
   the authenticated, currently authorized API. Snooze, dismiss, and complete
   actions are authenticated, actor-scoped, and idempotent.

Deduplicate by reminder, recipient, channel, and occurrence. Delivery is
at-least-once: persist the provider outcome and use a stable notification ID
and FCM collapse key, but do not claim exactly-once delivery after an
ambiguous provider timeout. Delivery history distinguishes pending, sent,
suppressed, retrying, and terminal failure. A disabled Android notification
permission remains visible as suppressed; it is not retried as a server error.

### Android experience

Add notification permission/token registration handling, preference and
delivery-history surfaces, and reminder deep links/actions. Permission denial
must leave the rest of the app usable and explain that push delivery is off.
Notification previews remain generic on the lock screen. FCM credentials are
runtime secrets; no key or token is committed to source or fixtures.

## MIV-17 — Family Kitchen scoped recipe contract

### Principal and scope

Add a versioned service API using a dedicated bearer credential, separate from
Kitchen user JWTs. Every operation carries an Assistant `family_id` and
`member_id`; Kitchen validates an explicit persisted mapping from those IDs to
Kitchen users. Provision mappings explicitly through an authorized setup path.
Never infer identity by matching usernames or display names. If credentials or
mappings are missing, reject the operation clearly and fail closed.

Recipe visibility is `private` or `family`. A private recipe is readable only
by its mapped owner. A family recipe is readable by mapped members of that
family; editing and deleting remain owner-only unless the Kitchen's existing
administrator policy explicitly grants access. Unscoped legacy recipes retain
their existing shared-catalog behavior; do not auto-import them into a family
or silently route scoped writes through legacy endpoints.

### Versioned operations

Expose these v1 routes:

- `POST /api/integrations/miveralta/v1/recipes`
- `GET /api/integrations/miveralta/v1/recipes?q=&cursor=&limit=`
- `GET /api/integrations/miveralta/v1/recipes/{recipe_id}`
- `PATCH /api/integrations/miveralta/v1/recipes/{recipe_id}`
- `DELETE /api/integrations/miveralta/v1/recipes/{recipe_id}`

Every request uses the service bearer token and `X-Miveralta-Family-ID` and
`X-Miveralta-Member-ID` UUID headers. Create also uses an `Idempotency-Key`
header; edit/delete send `If-Match` with the expected integer version. The
normalized recipe payload contains title, optional description, ingredients
(`name`, optional `quantity` and `unit`), instruction steps, known
preparation/cooking minutes, categories/tags, `private`/`family` visibility,
and optional source URL/attribution. Unknown fields stay unknown; do not fill
missing ingredients or instructions with generated guesses. Responses contain
`recipe_id`, `version`, `visibility`, and `canonical_url`. A missing or
inaccessible recipe returns the same 404 response.

Create requires a caller-generated idempotency key and payload fingerprint:
same key and same payload returns the original recipe/result; same key with a
different payload returns a conflict. Edit and delete require the expected
version and return a conflict on stale versions. Cross-family and unauthorized
private reads return the same not-found response to avoid existence leaks.
List/search is cursor-paginated and applies family/member authorization before
ranking, snippets, counts, or response construction.

### All read paths

The authorization predicate must apply to direct API reads and every
derived/materialized path: search vectors and suggestions, menus and meal
planning, recommendations, exports, thumbnails, images, PDFs, and static or
cached file URLs. Scoped recipe assets must not be exposed from an unguarded
public static directory; serve them only through an authorized handler or an
equivalent short-lived access mechanism. Keep legacy shared recipe behavior
compatible. Visibility changes and deletion invalidate stale indexes, menus,
caches, and asset references before they can expose content.

The Kitchen PR includes contract/OpenAPI fixtures, positive and negative
family/owner tests, idempotency and stale-version tests, legacy regression
tests, and tests for each direct and derived read path.

## MIV-18 — Assistant recipe workflow

Accept member-provided text or supported public web links. For URL retrieval,
allow only bounded HTTP(S) fetches: validate resolved addresses and every
redirect, reject private/loopback/link-local/reserved destinations, and enforce
timeouts, response-size limits, and supported content types. Do not fetch
internal services or arbitrary files.

Extract only recipe facts present in the input. Preserve the source URL or
capture reference and attribution. Mark incomplete recipes and ask a focused
question when title, ingredients, or usable instructions are missing; never
invent them. Keep unconfirmed drafts private in Assistant. Saving/editing
requires exact member confirmation through the existing action boundary,
including the selected visibility and the exact recipe snapshot.

The Kitchen adapter implements the v1 fixture contract, uses an idempotency key
bound to the confirmed action, and stores the partner recipe ID/version and
canonical URL as a reference. Search and edits are delegated to Kitchen; the
Assistant does not become a second recipe catalog. Only ACL-safe references
and provenance enter Assistant search/indexes, and a private Kitchen recipe
must not be copied into family-visible Assistant context.

If Kitchen is unconfigured, unavailable, or rejects a stale edit, retain the
draft and show **Not saved** with a retry or refresh path. Do not report success
until Kitchen returns a confirmed recipe ID. Android shows draft, confirmation,
save, retry, search, and edit status without hiding the owning Kitchen record.

Test with versioned contract fixtures and a mock transport: duplicate retries
return one recipe ID; mismatched payload reuse conflicts; partial extraction
asks rather than fabricates; unavailable Kitchen retains a private retryable
draft; authorization changes do not leave stale references.

## MIV-19 — Movie Catalog safe-add contract

### Service API and identity

Add a service-authenticated v1 get-or-create operation keyed by the exact
`(TMDB media type, TMDB ID)` pair, where TMDB media type is `movie` or `tv`.
Use a dedicated service credential, not an end-user JWT:

- `GET /api/integrations/miveralta/v1/media/tmdb/{tmdb_type}/{tmdb_id}`
- `POST /api/integrations/miveralta/v1/media` with `Idempotency-Key`.

The create request contains `tmdb_id`, `tmdb_type`, the selected catalog
category, and optional cartoon subtype. Catalog retrieves trusted metadata
using its own TMDB credentials rather than trusting client-supplied titles or
posters. Persist the Assistant integration as the origin and retain the
initiating member in audit metadata when available. Return `media_id`,
`created`, and the canonical authenticated URL. The GET returns that result
for one match, 404 when absent, and 409 when legacy data is ambiguous.

Enforce identity atomically with a normalized provider-identity record and a
database uniqueness guard. Serialize first-time resolution for the same key;
reuse a single existing matching legacy row, create one row plus identity in
one transaction when none exists, and return a conflict when multiple legacy
rows match. Existing web and bot confirmation paths must use the same
get-or-create logic so they cannot bypass deduplication.

Before adding the uniqueness guard, run a read-only inventory of legacy TMDB
identities and document duplicate counts. Never delete or merge a legacy media
row automatically. Ambiguous identities remain explicit conflicts until
resolved by an authorized operator; safe-add must not create another copy for
them. Retries with the same idempotency key and payload return the original
result; key reuse with a different payload is a conflict.

### Authenticated deep link

The canonical link targets `/media/{media_id}` on the existing Movies
application. The route loads the catalog record after authentication and opens
its detail view. If authentication is required, preserve only a validated
same-origin internal return path through login, then restore the requested
media. Unknown IDs show a normal not-found state. Do not turn the route into an
open redirect.

Tests cover simultaneous requests, retry after a lost response, movie-vs-TV
identity separation, legacy single-match reuse, duplicate conflict behavior,
legacy web/bot compatibility, and login/deep-link restoration. No direct
Assistant-to-Movie-DB access is allowed. MIV-20's TMDB search/conversation
workflow is explicitly out of scope.

## Cross-repository verification and delivery

- Keep versioned Kitchen and Movie Catalog request/response fixtures in
  `family-assistant`; partner PRs publish matching OpenAPI and contract tests.
- Run each repository's lint, type/build, and focused/full test suites. Include
  concurrent/idempotency and cross-scope negative tests, not only happy paths.
- Do not use real family content or credentials in fixtures. Keep integration
  secrets in runtime configuration and error responses/logs free of secrets and
  private recipe/reminder contents.
- Create one PR per repository, cross-link them, and do not merge or deploy
  them. No VPS inspection or modification is needed to validate these contracts.

## Source requirements

- `docs/superpowers/plans/2026-12-06-miveralta-v1.3-tickets.md`: MIV-16 to
  MIV-19 scope and acceptance criteria.
- `docs/miveralta_assistant_specification_v1.3.md`: §§10.5, 10.8, 11.1–11.3,
  11.4, 12.5, 14.2, and 14.3.
- Existing queue/outbox: `backend/app/domains/jobs/queue.py`.
- Existing partner data shapes: Kitchen `backend/app/models.py`; Movies
  `backend/app/models.py` and `backend/app/routers/resolve_router.py`.
