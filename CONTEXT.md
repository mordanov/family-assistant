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
