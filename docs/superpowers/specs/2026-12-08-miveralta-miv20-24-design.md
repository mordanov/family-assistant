# Miveralta Assistant MIV-20–24 Design

**Status:** Approved direction; written-spec review pending  
**Date:** 2026-12-08  
**Scope:** MIV-20, MIV-21, MIV-22, MIV-23, and MIV-24. MIV-25 remains a separate PR.

## Goal and boundaries

Deliver the next five v1.3 tickets as one `family-assistant` feature branch and
one PR. The merged MIV-17 Kitchen and MIV-19 Movie Catalog contracts remain
the systems of record for partner data. MIV-20–23 add Assistant-side workflows
and lifecycle controls; MIV-24 adds digest-based CI/CD. No Kitchen or Movie
Catalog changes are planned unless implementation proves a published contract
insufficient. No production deployment is part of this PR.

The user clarified that the production environment is the existing VPS and
that local Docker deployments are staging; local staging data need not persist.
The deployment workflow will validate the exact candidate image in an isolated,
disposable local Compose stack, then allow an authorized manual promotion of
that same digest to the VPS.

## Approaches considered

1. **Assistant-owned provider adapters and workflows (recommended).** Keep the
   OAuth, provider clients, confirmation state, references, privacy lifecycle,
   Android UX, and deployment orchestration in `family-assistant`. Reuse the
   existing action/interaction boundary and the merged partner contracts.
   This gives one coherent PR without duplicating Kitchen or Movies data.
2. **Split provider work across partner repositories.** This is warranted only
   if the existing versioned contracts fail an acceptance case. Otherwise it
   adds coordination and violates the requested single-PR grouping.
3. **Create a separate integration service.** This adds another runtime,
   credential boundary, network path, and deployment surface without a current
   need; reject for this release.

## MIV-20 — Movie workflow

The Assistant searches TMDB through a typed backend adapter and returns native
choices with title, year, and media type. Ambiguous results require selection;
the Assistant never guesses between movie and TV identities. For the selected
`(TMDB type, TMDB ID)`, it queries the MIV-19 safe-add contract. An existing
catalog entry returns its authenticated canonical link. A new entry is staged
as an owner-bound, one-use confirmation that identifies the exact selection
and catalog action before the idempotent add.

Assistant persists only the Movie Catalog ID, canonical link, originating
TMDB identity, and action outcome metadata. It does not copy titles, posters,
or other catalog-owned fields as a second catalog. If an add times out, it
looks up the exact TMDB identity before retrying with the same idempotency key.
If the outcome remains ambiguous, the action stays pending/unknown and the app
does not claim success. Missing credentials or provider failures preserve the
request and show an explicit retryable failure.

## MIV-21 — Google connections

Each Google connection belongs to an authenticated Assistant User; it is not
the User's application identity. The backend starts an expiring
Authorization-Code transaction bound to the active User and device, validates
the returned state, exchanges the code server-side, and encrypts refresh
tokens at rest. The Android callback contains only a short-lived, single-use
opaque completion code; it never contains provider tokens. The app redeems
that code through the authenticated API.

Account and calendar discovery is read-only. A User explicitly selects which
calendars are shared with the family and whether the connection may be used
for supported actions. Discovery alone grants neither sharing nor writes.
Access checks combine active membership, selected calendar, configured
permission, and provider capability. The app shows connection status and
provides an explicit disconnect path that revokes/erases stored credentials
and disables sharing. A revoked or missing credential is an honest
disconnected/error state, not a successful no-op.

## MIV-22 — Calendar actions

Calendar search, event selection, and writes use typed Assistant actions.
Multiple matches, conflicts, missing time details, and recurring
occurrence-versus-series scope create focused choices or clarifications.
Create, reschedule, and cancel require an exact owner-bound confirmation
snapshot containing the selected account/calendar, event, local time and
timezone, and before/after effect. Provider etags/preconditions are rechecked
before a write; a changed event invalidates the snapshot and requires renewed
confirmation.

Persist only the external event reference and minimal action/audit outcome
needed for reconciliation. Calendar writes use stable action identity so a
timeout can be reconciled by event ID and action marker; updates/cancellations
re-read provider state before retry. Never blindly repeat an uncertain create
or report success without a confirmed provider result. Android displays the
account/calendar, exact before/after time, occurrence/series scope, and final
outcome.

## MIV-23 — Privacy lifecycle and operating controls

Exports and deletions are explicit, asynchronous, idempotent operations scoped
to the requesting User or authorized family scope. A User export includes only
that User's Assistant-owned data and authorized attachments; it excludes
provider credentials and other Users' private data. A family export contains
family-visible records and does not broaden access to private member records.

Deleting a User revokes device sessions and Google credentials, removes that
User's private Assistant data, and deletes associated files and derived
indexes. Family-visible records that remain useful to other members remain
family-owned with creator attribution anonymized to a former member. Family
deletion requires an authorized User with the administrator role and exact
confirmation;
it removes Assistant-owned records and derived data. Kitchen-owned records
are deleted only when the Kitchen API authorizes that owner-scoped deletion;
otherwise the Assistant detaches its reference and reports that partner data
remain. Disconnecting Google or deleting an Assistant reference never deletes
Google events or shared Movie Catalog records.

Retention policy:

- Raw audio is retained for 30 days after successful processing by default;
  the duration is configurable. Audio for failed processing remains available
  until the owner resolves or deletes it.
- Captures, transcripts, and conversation history remain until the scoped
  deletion workflow removes them; derived topics, relationships, and
  embeddings follow their source record and are invalidated immediately on
  deletion or visibility loss.
- Audit events contain operation codes, actor/reference IDs, and timestamps,
  not payloads, secrets, or free-form private content. Their retention is
  configurable independently from user content.

Apply existing attachment-size limits and rate-limit conventions, then add
configurable per-User/family usage budgets and usage visibility. Diagnostics
report safe operation codes, counts, and timings only; provider credentials,
raw prompts, event descriptions, and private payloads must not enter logs or
metrics.

## MIV-24 — Deployment workflow

Keep pull-request CI as the required gate. After a successful merge to
`main`, build and publish one backend image tagged with the commit SHA and
capture its immutable GHCR digest. Run a disposable local Compose staging
deployment using that digest, an isolated project/database/attachment volume,
and no live provider credentials. Run Alembic once, then verify API readiness,
the admin page, and worker/scheduler health. Clean up only the staging project
created for that run; never touch a developer's existing Compose project or
the production VPS during staging.

Production promotion is a separate `workflow_dispatch` operation. It accepts a
successful staging run identifier, retrieves that run's image digest, verifies
the run is from protected `main`, and uses the `production` GitHub Environment
with required reviewers. It does not rebuild the image. SSH uses a pinned
`known_hosts` value and a dedicated deployment key; a global concurrency group
serializes production changes.

The remote deployment script operates only in the existing `web-folders`
Compose project and only on `assistant-api`, `assistant-worker`,
`assistant-scheduler`, and the one-shot `assistant-migrate` service. It records
the previous Assistant image reference without printing or rewriting unrelated
secrets, stops Assistant writers when required by the migration sequence, runs
Alembic exactly once, and updates only the three long-running Assistant
services. Production sets the environment to `production` and leaves the probe
credential blank. It verifies public HTTPS readiness/admin routes and
container health. Shared services and volumes are never restarted, removed, or
reconfigured.

On migration failure, block rollout and restore the prior Assistant image
reference when the database remains compatible. If post-migration health fails,
automatically restore the prior digest only for a migration set explicitly
verified as backward-compatible; otherwise stop and surface a failed rollout
for operator recovery. MIV-20–24 schema changes must be additive and
backward-compatible with the previous Assistant image. Production promotion
does not perform backup/restore rehearsal or other MIV-25 release-proof work.

## Error handling and user experience

All external calls distinguish unavailable, unauthorized/revoked, conflict,
timeout/unknown, and confirmed-success states. Pending interactions are
single-use, owner-bound, and tied to the exact provider/resource snapshot.
Android screens provide loading, empty, retry, disconnected, conflict, and
completed states with localized strings and accessible labels. No external
write is inferred from provider content or performed from a stale confirmation.

## Verification

- Movie contract tests cover movie/TV identity separation, existing-entry
  lookup, ambiguous requests, idempotent retry after timeout, missing
  credentials, and canonical authenticated links.
- Google tests cover state mismatch/replay, callback code expiry/replay,
  encrypted token storage, multiple accounts/calendars, explicit sharing,
  disconnect, revoked credentials, and cross-User/family access.
- Calendar tests cover conflicts, ambiguous matches, timezone/DST
  confirmation snapshots, occurrence versus series, stale etags, and
  timeout reconciliation without duplicate writes.
- Privacy tests cover private/family export boundaries, deletion of files and
  derived indexes, user/family authorization, retryable deletion, Kitchen
  ownership behavior, and preservation of externally owned Movies/Google
  records. Logging assertions reject secrets and unnecessary personal content.
- Deployment tests validate workflow YAML and scripts, immutable digest
  handoff, staging isolation/cleanup, one migration invocation, strict SSH
  host verification, production environment gating, service allowlists,
  health checks, and compatible rollback behavior. Run the staging stack
  locally with disposable data; do not execute a production deployment in
  this work.
- Run backend lint/types/tests and migration parity, OpenAPI/contract tests,
  Android unit/UI tests, admin Web checks, and backend image build.

## Exclusions

MIV-25 remains a separate PR: private APK distribution, full
release/restoration proof, backup/restore verification, production
rollout/rollback rehearsal, broader resource/latency measurements, and
operational runbooks beyond the MIV-24 deployment setup instructions.
