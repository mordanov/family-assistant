# Family Assistant

## Language

**Family**:
A named group with timezone and default visibility.
_Avoid_: Household
<!-- source: backend/app/domains/identity/models.py:34-42 -->

**User**:
A family-associated person with display name, role and active/disabled status.
_Avoid_: Account
<!-- source: backend/app/domains/identity/models.py:45-62 -->

**Device**:
An enrolled Android installation associated with a user, with status and device-session credentials.
_Avoid_: Client
<!-- source: backend/app/domains/identity/models.py:66-85 -->

**Android release**:
A signed Family Assistant APK distributed by the Assistant server. Its numeric version code determines whether the installed app can offer it as an update.
<!-- source: android/app/src/main/java/ru/miveralta/assistant/AndroidUpdates.kt; .github/workflows/build-deploy.yml -->

**Enrollment request**:
A time-limited request to add a user or device to a family, with pending, approved, rejected, expired or cancelled status.
_Avoid_: Invitation
<!-- source: backend/app/domains/identity/models.py:100-131 -->

**Capture**:
Original content submitted by a member, with source, text or URL, and possibly attachments; visibility can change.
_Avoid_: Message
<!-- source: backend/app/api/v1/schemas/assistant.py:42-96 -->

**Conversation**:
A thread of ordered user and assistant messages and captures. Android restores the newest page in chronological order, catches up by sequence, and scopes conversation state to the active device enrollment.
_Avoid_: Chat session
<!-- source: backend/app/api/v1/schemas/assistant.py:98-103,220-246; android/app/src/main/java/ru/miveralta/assistant/conversation/ConversationRepository.kt:14-57 -->

**Interaction**:
A pending clarification, choice or proposed-action confirmation with a prompt and resolution state.
_Avoid_: Dialog
<!-- source: backend/app/api/v1/schemas/assistant.py:151-218 -->

**Action**:
An assistant intent with a validated local result or an owner-bound confirmation; extraction evidence and idempotent outcomes prevent untrusted or replayed turns from applying unintended changes.
Local rules require owner confirmation before creating a private task or a one-time personal reminder.
_Avoid_: Command
<!-- source: backend/app/api/v1/schemas/assistant.py:105-149,255-267; backend/app/domains/capture/assistant_types.py:9-61; backend/app/domains/capture/actions.py:463-530,576-600 -->

**Search**:
Member-scoped, paginated retrieval of captures using lexical ranking and optionally configured semantic vectors; snippets and related references are built only from currently authorized captures. Android opens a selected result through the authorized capture-detail API; search does not generate an answer.
_Avoid_: Answer
<!-- source: backend/app/api/v1/schemas/assistant.py:111-127; backend/app/domains/knowledge/search.py:87-251; android/app/src/main/java/ru/miveralta/assistant/ui/SearchScreen.kt:36 -->

**Topic**:
A bounded label extracted from a capture and used as searchable metadata; it does not rewrite the capture or establish a factual summary.
_Avoid_: Category
<!-- source: backend/app/domains/capture/assistant_types.py:50-68; backend/app/domains/knowledge/models.py:46-56 -->

**Relationship suggestion**:
An inferred, provenance-bearing link between two earlier/current captures with confidence and pending, accepted, rejected or expired status; member APIs return cursor pages, and review can accept, reject or undo without merging captures.
_Avoid_: Merge
<!-- source: backend/app/api/v1/schemas/assistant.py:130-153; backend/app/domains/knowledge/relationships.py:18-248 -->

**Idea**:
A titled, editable family record that may be private or family-visible, can carry topics, be searched by text, and link to authorized source captures, trips and tasks.
_Avoid_: Suggestion
<!-- source: docs/miveralta_assistant_specification_v1.3.md:1356-1360 -->

**Trip**:
A searchable travel record with a destination, date range, participants, preparation items and links to ideas, tasks and authorized captures; date changes retain their history.
_Avoid_: Event
<!-- source: docs/miveralta_assistant_specification_v1.3.md:1377-1381 -->

**Task**:
A work item with due-time provenance, priority, status, visibility, optional assignee, authorized source captures and topics; assigning to another active family member requires an exact owner-bound confirmation, and an assignee can access only the task assigned to them unless it is family-visible. Actor-scoped capabilities distinguish owner editing from owner/assignee status updates without exposing owner identifiers.
_Avoid_: Reminder
<!-- source: docs/miveralta_assistant_specification_v1.3.md:1362-1368 -->

**Reminder**:
An owner-created notification intent with an explicit user or family recipient, timezone-aware delivery time, optional bounded daily/weekly recurrence, and completion/dismissal state. A reminder is not a Task; it asks when to notify rather than representing work to do. Each due occurrence has its own delivery outcome.
_Avoid_: Task
<!-- source: backend/app/api/v1/schemas/notifications.py; backend/app/domains/notifications/service.py -->

**Recipe draft**:
An owner-private Assistant copy of explicitly extracted recipe facts, kept in `draft` or `not_saved` until its exact payload and visibility are confirmed. Saved-recipe edits use exact confirmation; a stale-version conflict keeps the private edits until the owner refreshes current Kitchen details and confirms again.
_Avoid_: Recipe catalog
<!-- source: backend/app/api/v1/schemas/recipes.py; backend/app/domains/recipes/service.py -->

**Kitchen recipe reference**:
A family/member-scoped pointer to the Kitchen-owned recipe ID, version and canonical URL; Assistant does not become a second catalog or bypass Kitchen access rules.
_Avoid_: Local recipe
<!-- source: backend/app/domains/recipes/contracts.py; backend/app/domains/recipes/client.py -->

**Notification delivery**:
The outcome for one reminder occurrence, delivered by a leased queue worker using generic data-only FCM and an opaque notification deep link.
_Avoid_: Reminder text push
<!-- source: backend/app/domains/notifications/delivery.py; backend/app/api/v1/notifications.py -->

**Shopping list**:
The single default list for a family; its items and mutations are scoped to the authenticated member's family.
_Avoid_: Cart
<!-- source: backend/app/api/v1/member.py:274-332; backend/app/domains/shopping/service.py:98-121 -->

**Shopping item**:
A normalized, family-visible list entry with quantity, unit, optional category and authorized source capture; compatible duplicate additions do not change quantity, and purchased or removed items can be restored when no matching active item exists.
_Avoid_: Product
<!-- source: docs/miveralta_assistant_specification_v1.3.md:1370-1375; backend/app/domains/shopping/service.py:241-325,402-430 -->

**Movie reference**:
An Assistant pointer to a Movie Catalog-owned record by stable media ID and canonical authenticated URL; Assistant keeps only origin/action metadata, not a duplicate catalog record.
_Avoid_: Assistant movie
<!-- source: docs/superpowers/specs/2026-12-08-miveralta-miv20-24-design.md:36-52; docs/superpowers/specs/2026-12-07-miveralta-miv16-19-design.md:189-220 -->

**Google authorization flow**:
A short-lived OAuth transaction bound to one authenticated User and Device; provider callback completion is redeemed once through the same device session, and no provider token is returned to Android.
_Avoid_: OAuth session
<!-- source: backend/app/domains/google/models.py; backend/app/domains/google/service.py -->

**Google connection**:
A linked external Google identity owned by an Assistant User; it may expose multiple calendars and stores its refresh token encrypted. A failed provider revocation remains pending with the encrypted token retained for retry; reconnect is blocked until revocation succeeds.
_Avoid_: Assistant account
<!-- source: backend/app/domains/google/models.py; docs/superpowers/specs/2026-12-08-miveralta-miv20-24-design.md:54-70 -->

**Calendar**:
A Google calendar discovered through a Google connection; family sharing and action permissions default off, are explicitly owner-selected, and action permission also requires provider write capability.
_Avoid_: Google account
<!-- source: backend/app/domains/google/models.py; docs/superpowers/specs/2026-12-08-miveralta-miv20-24-design.md:54-88 -->

**Calendar event reference**:
An Assistant pointer to a Google-owned event scoped by its connection, calendar and event/recurrence scope; Assistant does not copy or own the provider event.
_Avoid_: Local calendar event
<!-- source: docs/superpowers/specs/2026-12-08-miveralta-miv20-24-design.md:73-90; docs/miveralta_assistant_specification_v1.3.md:1403-1415,1656-1680 -->

**Calendar action**:
A one-use, owner-bound create, reschedule or cancel operation for a Google Calendar event; it is tied to an exact provider snapshot and is executed only after confirmation.
_Avoid_: Calendar command
<!-- source: docs/superpowers/specs/2026-12-08-miveralta-miv20-24-design.md:73-90 -->

**Data export**:
An owner- or authorized-family-scoped archive of Assistant-owned records and authorized attachments; user scope includes only the requester's records, and family scope includes only family-visible records. It excludes provider credentials and other Users' private data.
_Avoid_: Backup
<!-- source: docs/superpowers/specs/2026-12-08-miveralta-miv20-24-design.md:92-99; docs/miveralta_assistant_specification_v1.3.md:2008-2016 -->

**Deletion request**:
An explicit authorized request to remove Assistant-managed data and derived material; Google refresh credentials are revoked before local deletion, and revocation failures keep cleanup retryable. Preserved family-visible records have former-member attribution, while Assistant references to Kitchen, Movies, and Google Calendar are removed and known partner-owned records are reported as remaining. Partner records are changed only through their owning service's authorization. Android can create a fresh request after a user deletion request fails or expires.
_Avoid_: Disconnect
<!-- source: docs/superpowers/specs/2026-12-08-miveralta-miv20-24-design.md:100-109; docs/miveralta_assistant_specification_v1.3.md:2008-2016 -->

**Privacy deletion receipt**:
The server's deletion-confirmation response, retained in encrypted Android session storage after device revocation until the user acknowledges the partner-data report.
_Avoid_: Deletion status
<!-- source: android/app/src/main/java/ru/miveralta/assistant/PrivacyState.kt; android/app/src/main/java/ru/miveralta/assistant/session/SessionStore.kt -->

**Retention policy**:
A configurable cleanup rule for Assistant-owned data; processed raw audio, export archives, and audit events have independent retention periods, while derived indexes and references follow their source record's lifecycle.
_Avoid_: Expiry
<!-- source: docs/superpowers/specs/2026-12-08-miveralta-miv20-24-design.md:111-124; docs/miveralta_assistant_specification_v1.3.md:2008-2016 -->
