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

## Android conversation, inbox and search

**Source:** Active Android device enrollment, server conversation/messages, pending interactions, relationship suggestions, and member search query.\
**Sink:** Enrollment-scoped chat state, inbox/search UI, and authorized capture detail.\
**Transformations:** The app restores the current conversation and newest message page, reverses that page for chronological display, then catches up with `after_seq`; chat capture processing status is polled with a bounded lifecycle-aware flow. Inbox reads pending interactions and cursor-paginated relationship suggestions, appending more suggestions on demand, and submits typed resolutions. Search calls the member endpoint and opens a selected hit through the authorized capture-detail endpoint. Owner changes clear conversation, inbox and search state.
**Shape at each step:** `Conversation` plus paginated `Message`; typed `Interaction`/relationship resolutions; `SearchRequest` → `Page<SearchHit>` → authorized `Capture`.\
**Source:** `android/app/src/main/java/ru/miveralta/assistant/conversation/ConversationRepository.kt:14-83`; `android/app/src/main/java/ru/miveralta/assistant/AppViewModel.kt:28-245`; `android/app/src/main/java/ru/miveralta/assistant/ui/{ChatScreen,InboxScreen,SearchScreen}.kt`; `backend/app/api/v1/member.py:79-151,395-470`.

**Scope note:** These are representative flows, not a complete inventory. External action execution is not established by the cited conversation paths.
