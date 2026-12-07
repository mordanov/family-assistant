# MIV-13/14/15 — Family Ideas, Trips, Tasks, and Shopping

## Goal and scope

Deliver MIV-13 Ideas and Trips, MIV-14 Tasks, and MIV-15 Shopping together in one feature branch and one PR based on merged `main`. The work adds backend records and member APIs, typed assistant actions where the ticket requires them, and usable Android screens. It does not add Web administration, external integrations, notifications, or production deployment.

## Decisions and assumptions

- Ideas and trips default to family visibility; either may be private when explicitly requested.
- Tasks default to private to their creator. Family visibility is explicit. Assigning a task to another active family member requires an exact, owner-bound confirmation. An assignee may access only that assigned task, not the creator's other private records.
- Shopping uses one default family list. A second active item with the same normalized name and compatible unit is returned rather than added; repeated adds never silently increase quantity. Known compatible units normalize to a shared unit key; incompatible units require a choice between retaining a separate item or using the existing unit. Item removal requires confirmation; purchase and undo are reversible.
- A trip date edit appends the previous and new date range with actor and timestamp. Participant changes do not bypass the trip's visibility rules.
- Existing member-scoped `ContentAccess`, temporal resolution, conversation interactions, and action confirmation contracts remain the authorization and time foundations.
- The example “Bring fennel seeds from Russia” should create or suggest a family idea, preserve its source capture, and be retrievable through authorized search. Untrusted model output never writes directly to storage.
- Tests use synthetic records and mocked provider output. Do not access or modify the VPS.

## Design

Create separate Ideas, Trips, Tasks, and Shopping domain services with Pydantic request/response contracts and SQLAlchemy persistence. A single Alembic migration adds the records, strongly typed association tables for capture/entity links, and indexes/check constraints. Every list, detail, mutation, and linked reference is authorized in SQL or by a scoped service query before content is returned. Trip date history is append-only.

Ideas support title, description, tags/topics, private/family visibility, capture references, and links to trips and tasks. Trips support destination, date range, family participants, preparation/packing items, linked ideas/tasks, and relevant captures. Tasks support title/description, due date/time using the MIV-09 temporal contract, priority, private/family visibility, optional assignee, source captures/topics, and open/in-progress/completed/cancelled status; complete and reopen are explicit transitions. The family shopping list stores normalized active names, quantity/unit, optional category, source capture, and active/purchased/removed state. A database uniqueness constraint on list, normalized name, and normalized unit key plus transaction-safe insert makes concurrent compatible duplicate adds converge without changing quantity.

Member APIs expose paginated lists, detail and constrained patch operations for Ideas, Trips, Tasks, and Shopping. A small family-member listing exposes only active member IDs and display names for participant/assignee selection. Mutations validate every referenced ID against the caller's family and visibility. Delete/removal is either a reversible status transition or a confirmation-gated operation; it never cascades to source captures.

Assistant processing treats extraction as untrusted input. It validates intent-specific typed arguments, applies family membership, visibility, time, ambiguity, and idempotency rules, then executes only allowed local actions through domain services. Simple explicit idea/task/shopping writes may complete automatically under the specification's safe policy. Ambiguous values ask one focused question; assignment to another member stages an exact confirmation. The “fennel seeds from Russia” source is linked only when a permitted capture reference is unambiguous; otherwise it remains a review suggestion.

Android adds localized Ideas, Trips, Tasks, and Shopping screens in the existing drawer. Screens have loading, empty, error/retry, and populated states; create/edit forms; accessible labels; and concise confirmation for destructive or cross-member changes. Shopping supports purchase/undo, the explicit incompatible-unit choice, and prevents accidental quantity changes on duplicate add. Owner changes clear in-memory domain state. The screens use the authenticated API and do not cache one member's records for another enrollment.

## Verification

- Backend contract and service tests cover family/private isolation, cross-family IDs, inactive members, task assignment confirmation and exact scope, trip history preservation, and capture/source authorization.
- A PostgreSQL concurrency test races two family members adding the same active “milk” item and proves only one row exists and quantity is unchanged; incompatible units remain unresolved until a choice.
- Assistant tests use mocked extractions to verify the fennel-seed capture/source journey, ambiguous-date clarification, and rejection of malformed or unauthorized references.
- Android unit/API and Compose tests cover request serialization, owner-state clearing, loading/error/empty/populated screens, task assignment confirmation, shopping duplicate/purchase/undo/removal confirmation, localization, and accessible control labels.
- Run backend tests, Ruff, mypy, Alembic model parity, OpenAPI/contract tests, Android unit tests, and backend Docker build. Do not deploy.
