# Data Flow — Family Assistant

> Where data originates, how it transforms, and where it ends up.

## Android capture to processing

**Source:** Android capture, share or voice input.\
**Sink:** Room pending-capture row and staged files, then backend capture, attachment links, messages, processing run/job and result.\
**Transformations:** Validate input → persist staged files and queue row → schedule network worker → upload attachments → create authenticated, idempotent capture → append user message and enqueue job → worker processes and updates status.\
**Shape at each step:** `PendingCapture`; multipart `{file, kind}`; `CaptureCreate {source, text?, url?, attachment_ids?, conversation_id?, visibility?, client_created_at}`; persisted capture and processing records.\
**Source:** `android/app/src/main/java/ru/miveralta/assistant/capture/CaptureRepository.kt:43-142`; `backend/app/api/v1/schemas/assistant.py:42-61`; `backend/app/domains/capture/service.py:128-205`; `backend/app/domains/capture/processing.py:128-215`.

## Enrollment and approval

**Source:** Android display name and device request.\
**Sink:** Enrollment, member and device records, then a delivered Android session.\
**Transformations:** Idempotent enrollment request → store keyed hashes → admin chooses create/attach member → approve request/create device → one-time poll delivers session.\
**Shape at each step:** `EnrollmentCreateRequest`; request ID, code, poll token and expiry; member/device records; session response.\
**Source:** `android/app/src/main/java/ru/miveralta/assistant/enrollment/EnrollmentController.kt:81-163`; `backend/app/api/v1/member.py:89-141`; `backend/app/domains/identity/enrollment.py:107-201,282-354`.

## Admin login and review

**Source:** Admin browser form.\
**Sink:** Admin session cookie and enrollment/member/device/audit changes.\
**Transformations:** Typed same-origin JSON → authenticate and rate-limit → issue secure HttpOnly cookie and CSRF token → use admin enrollment lookup/approval endpoints.\
**Shape at each step:** JSON login request; `AdminMe` response; session cookie; enrollment and approval requests.\
**Source:** `admin-web/src/api.ts:94-170`; `backend/app/api/v1/admin.py:102-180`.

## Conversation and interaction resolution

**Source:** Capture processing and member interaction-resolution request.\
**Sink:** Sequenced conversation messages, interaction/action state and, for answer/choice, a chat-text capture.\
**Transformations:** Append user capture message → process conversation context → append assistant reply/prompt/action → validate idempotency, state and expiry during resolution → persist resolution or confirmation/rejection.\
**Shape at each step:** `{conversation_id, capture_id, seq, role, text}` messages; typed resolve request; interaction/action result.\
**Source:** `backend/app/domains/capture/service.py:155-205`; `backend/app/domains/capture/processing.py:130-204`; `backend/app/domains/capture/conversation.py:96-120,352-420`; `backend/app/api/v1/member.py:379-410`.

## Capture search and relationship review

**Source:** Authenticated member query and the member's prior capture/conversation messages.\
**Sink:** Paginated search hits, topic metadata, and reviewable capture-relationship records.\
**Transformations:** Search applies member visibility in SQL, uses PostgreSQL full-text ranking, and when explicitly enabled embeds the query and merges version-matched vectors; an embedding-provider failure is logged and falls back to lexical-only results. Only accepted, current, mutually visible relationship links appear as related refs. Processing drops optional relationship candidates that do not reference an earlier user message before validating the assistant reply, then transactionally stores valid topics and inferred links with source/target sequence, confidence, rationale and model/prompt provenance. Members can accept, reject or undo a link; unknown, cross-thread, hidden-target and stale references are rejected or omitted.
**Shape at each step:** `SearchRequest` → `Page[SearchHit]` with `RecordRef` citations; extraction topics/reference candidates → `capture_topics` and `capture_relationships`; typed relationship decision → updated suggestion status.\
**Source:** `backend/app/api/v1/member.py:77-151`; `backend/app/domains/knowledge/{search,relationships,embeddings}.py`; `backend/app/domains/capture/{assistant,processing}.py`; migration `backend/alembic/versions/0008_knowledge_search.py`.

## Family ideas, trips, tasks and shopping

**Source:** Authenticated Android member requests through typed Retrofit methods and the member API.\
**Sink:** Family-scoped idea, trip, task and shopping rows, typed associations, trip-date history, and shopping idempotency records.\
**Transformations:** The API applies caller-family visibility before reads and validates linked captures, ideas, trips, tasks and active members before writes. Idea/trip text queries are applied within the authorized family scope; ideas, trips, tasks and shopping pages use cursor pagination. Archival is soft, and trip date changes append history. Task responses include actor-scoped `can_edit` and `can_update_status` capabilities so Android exposes only the owner- and assignee-allowed controls without revealing owner identifiers. Android task date/time input is resolved to an instant plus IANA zone only when that local time has exactly one valid zone offset; DST gaps and overlaps are rejected rather than silently shifted or guessed. Task status is checked against the transition graph, and assigning to another active member requires exact confirmation bound to task title and assignee. Private assigned tasks are visible only to their owner and specific assignee. Android link pickers read authenticated capture-history pages and send selected source IDs only; backend services revalidate every reference and return only currently authorized source refs. Shopping requests normalize names and compatible units, lock the family while resolving conflicts, and rely on the active-item unique index for concurrent duplicate safety. A compatible duplicate does not change quantity. Each add idempotency key and request hash maps to its resolved item, including duplicate outcomes.
**Shape at each step:** Typed `Idea`, `Trip`, `Task` and `ShoppingItem` requests/responses → scoped services → domain rows and association/history/idempotency rows → paginated or detail responses. Android stores screen state in memory under the active device ID, loads and appends cursor pages, refreshes authoritative lists after mutations, and cancels reads and clears state when the owner changes.\
**Source:** `android/app/src/main/java/ru/miveralta/assistant/api/AuthApi.kt:258-379`; `android/app/src/main/java/ru/miveralta/assistant/capture/CaptureRepository.kt:126-127`; `android/app/src/main/java/ru/miveralta/assistant/ui/RecordLinking.kt`; `android/app/src/main/java/ru/miveralta/assistant/AppViewModel.kt:87-185,296-341`; `backend/app/api/v1/member.py:91-332`; `backend/app/domains/{ideas,trips,tasks,shopping}/service.py`; migrations `backend/alembic/versions/20261207_0009_family_domains.py` and `20261207_0010_shopping_idempotency.py`.

## Assistant family-domain actions

**Source:** An authenticated member's current chat capture and the strict extraction provider response.\
**Sink:** Authorized Idea, Trip, Task or Shopping mutations; pending owner-bound task-assignment confirmations; an interpretation receipt for replay-safe completion actions.\
**Transformations:** The provider returns a versioned intent schema with intent-specific fields and a verbatim `source_phrase`; the assistant rejects phrases absent from the current message before execution. Ambiguous dates, participants, units, trip references or targets produce one focused clarification rather than a write. Valid actions call the same family-scoped domain services as the member API. Stable keys use capture, intent and normalized source phrase; create writes rely on service idempotency, while task-completion and shopping-purchase outcomes persist the resolved target in the capture's interpretation JSON. Reprocessing uses that receipt and rejects changed targets before mutation. Assignments to another active family member are staged as exact owner-bound confirmations; confirmation snapshots and receipts share the interaction transaction.
**Shape at each step:** `Extraction` → validated `ProposedIntent` → scoped domain request or `PendingInteraction` → domain response/receipt persisted with `Interpretation`.\
**Source:** `backend/app/domains/capture/assistant_types.py:9-72`; `backend/app/infrastructure/openai_capture.py:20-45,80-103`; `backend/app/domains/capture/assistant.py:241-270`; `backend/app/domains/capture/actions.py:463-530,576-600,798-895`; `backend/app/domains/capture/processing.py:201-250`; `backend/app/domains/capture/conversation.py:352-418`.

## Reminder scheduling and notification delivery

**Source:** A member-created or assistant-confirmed reminder, member notification preferences and an enrolled device's FCM permission/token registration.\
**Sink:** Reminder/occurrence rows, leased `reminder.deliver` jobs, per-device delivery history, and the Android notification screen/deep link.\
**Transformations:** The API validates recipient ownership, timezone-aware due instant and bounded daily/weekly recurrence. A scheduler transactionally inserts deduplicated occurrences; quiet hours change only queue availability, and an ambiguous fall-back end resolves to the later valid instant. A leased worker commits its lease before sending generic FCM data concurrently to eligible devices within the bounded per-attempt timeout. Delivery/token outcomes are persisted only if the worker still owns a valid lease; retryable failures remain retrying only while the leased job has attempts left, and final exhaustion persists a terminal failed delivery. The app resolves authorized history through the member API, filtering by the opaque notification ID for a deep link and showing an unavailable state if no authorized row matches; it never relies on the push payload as authorization. Permission-denied devices have their token erased and deliveries are recorded as suppressed. When an authenticated session becomes available, Android re-reads the current FCM token only if notification permission is already granted; otherwise it registers a null token and denied permission without prompting. FCM remains at-least-once if acceptance is followed by a timeout.
**Shape at each step:** `ReminderCreate` and timezone/quiet-hour/device preferences → reminder, occurrence/job and delivery rows → generic data-only FCM → authorized `NotificationHistoryItem` pages (general or ID-filtered) and idempotent snooze/dismiss/complete mutations.\
**Source:** `backend/app/api/v1/{notifications.py,schemas/notifications.py}`; `backend/app/domains/notifications/{service,delivery,models}.py`; `android/app/src/main/java/ru/miveralta/assistant/{notifications/PushService.kt,ui/NotificationsScreen.kt,AppViewModel.kt}`.

## Private recipe intake and Kitchen save

**Source:** A member's recipe URL/share or explicitly extracted recipe facts in a capture.\
**Sink:** An owner-private `RecipeDraftRow`, an exact Inbox confirmation, then a Family Kitchen recipe or a retained `not_saved` draft.\
**Transformations:** For recipe URLs, the Assistant follows bounded redirects only after validating each target's DNS results and public IPs, rejects credentials/unsupported MIME types, and caps response size and timeout. Structured recipe facts are extracted without inventing missing ingredients or steps. Draft list/detail/update routes are owner-scoped. A complete new draft stages a `recipe.save` confirmation; editing a saved recipe stages a `recipe.edit` confirmation bound to its stored Kitchen ID/version. Both digests bind visibility and the exact recipe snapshot; no Kitchen write occurs before confirmation. The Kitchen adapter translates Assistant `preparation_minutes`/`cooking_minutes` to the strict v1 wire fields `prep_minutes`/`cook_minutes` for scoped create/edit requests and maps those fields back on GET. It sends scoped v1 `PATCH` with the stored version in `If-Match`; a stale-version conflict retains the private edit and blocks retry. Only an explicit owner refresh performs scoped Kitchen v1 `GET`; success returns current content, updates the saved reference version, preserves the pending payload, and clears the old confirmation. Unavailable or unauthorized fetches leave the draft and old version unchanged. The owner must stage a fresh exact confirmation before a new `PATCH`, which remains version-guarded against later concurrent updates. Search is delegated to Kitchen and does not create an Assistant catalog.
**Shape at each step:** capture URL/facts or saved Kitchen reference → `FetchedRecipePage`/`RecipeFacts` or private edit draft → `RecipeConfirmation`/`action_digest` → versioned Kitchen v1 `POST`, `PATCH` or explicit `GET` refresh (wire fields `prep_minutes`/`cook_minutes`) → owner-only current details/status/search UI.\
**Source:** `backend/app/domains/recipes/{fetch.py,service.py,client.py,contracts.py}`; `backend/app/domains/capture/{assistant.py,actions.py}`; `backend/app/api/v1/{member.py,schemas/recipes.py}`; `backend/tests/fixtures/partners/family-kitchen/v1/`; `android/app/src/main/java/ru/miveralta/assistant/ui/RecipeStatusCard.kt`.

## Android conversation, inbox and search

**Source:** Active Android device enrollment, server conversation/messages, pending interactions, relationship suggestions, and member search query.\
**Sink:** Enrollment-scoped chat state, inbox/search UI, and authorized capture detail.\
**Transformations:** The app restores the current conversation and newest message page, reverses that page for chronological display, then catches up with `after_seq`; chat capture processing status is polled with a bounded lifecycle-aware flow. Inbox reads pending interactions and cursor-paginated relationship suggestions, appending more suggestions on demand, and submits typed resolutions. Search calls the member endpoint and opens a selected hit through the authorized capture-detail endpoint. Owner changes clear conversation, inbox and search state.
**Shape at each step:** `Conversation` plus paginated `Message`; typed `Interaction`/relationship resolutions; `SearchRequest` → `Page<SearchHit>` → authorized `Capture`.\
**Source:** `android/app/src/main/java/ru/miveralta/assistant/conversation/ConversationRepository.kt:14-83`; `android/app/src/main/java/ru/miveralta/assistant/AppViewModel.kt:28-245`; `android/app/src/main/java/ru/miveralta/assistant/ui/{ChatScreen,InboxScreen,SearchScreen}.kt`; `backend/app/api/v1/member.py:79-151,395-470`.

The Android owner-scoped view model also loads notification preferences/history/reminders and private recipe drafts/search results; it clears these states on device-owner change. Notification permission revocation clears the token registration, and every valid notification deep link emits a new navigation/refresh event—even for a repeated ID—while carrying only the opaque ID into the authenticated history view.

**Scope note:** These are representative flows, not a complete inventory. External action execution is not established by the cited conversation paths.
