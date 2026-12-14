# State Machines — Family Assistant

> Entity lifecycles. What states exist, how transitions happen, what guards them.

## Android update prompt

**Initial:** Hidden while checking at launch.\
**Transitions:** Hidden → offered only for valid metadata with a newer version code. Offline, invalid or older responses leave it hidden. Offered → hidden for this launch on dismissal or browser handoff; a failed browser handoff leaves the offer open for retry. Android owns installation.\
**Source:** `android/app/src/main/java/ru/miveralta/assistant/{AndroidUpdates,MainActivity}.kt`.

## Enrollment request

**States:** pending, approved, rejected, expired, cancelled\
**Initial:** pending\
**Transitions:**
- Creation → pending.
- pending → expired when the request is no longer open or its expiry has passed.
- pending → cancelled when cancellation is requested while the request is open.
- pending → approved or rejected by admin resolution.
**Source:** `backend/app/api/v1/schemas/member.py:13`; `backend/app/domains/identity/enrollment.py:214-216,241-244,256,271-274,427,465`.

## Job

**States:** pending, processing, completed, failed\
**Initial:** pending\
**Transitions:**
- Enqueue → pending.
- pending → processing when ready, of the requested type, and below the attempt limit; claiming sets a lease.
- processing → pending for eligible retry or defer while the lease is owned and unexpired.
- processing → completed on success; otherwise → failed when non-retryable or attempts are exhausted.
- Expired processing leases are settled using the retry/final-outcome rule.
**Source:** `backend/app/domains/jobs/queue.py:17-30,47-89,97-146`.

## Capture processing projection

**States:** received, processing, processed, needs_review, failed\
**Initial:** received\
**Transitions:**
- Processing starts with capture and run set to processing.
- A pending job projects to received; failed job projects to failed; a completed job with a result projects to that result status.
- A terminal run appends its outcome to the owner's conversation in the same transaction. Retried jobs do not append an error while still pending.
- A recognized local command stages a private task or one-time personal reminder as a pending confirmation; only exact owner confirmation can create the record. Missing or ambiguous details create a clarification instead.
**Source:** `backend/app/api/v1/schemas/assistant.py:17`; `backend/app/domains/capture/processing.py:128,172-186`.

## Pending interaction

**States:** pending, resolved, expired, cancelled\
**Initial:** pending\
**Transitions:**
- Creation → pending.
- A superseded pending prompt can transition to cancelled.
- A successfully resolved interaction transitions to resolved.
- Expiry is derived from a pending row whose expiry time has passed.
**Source:** `backend/app/api/v1/schemas/assistant.py:154`; `backend/app/domains/capture/conversation.py:132,179-182,239,319-328,419`.

## Capture relationship suggestion

**States:** pending, accepted, rejected, expired\
**Initial:** pending when confidence is below the documented 0.95 auto-accept threshold; accepted at or above it\
**Transitions:**
- Extraction creates one provenance-bearing relationship per source/target/type; duplicate extraction leaves the existing status and provenance unchanged.
- pending → accepted or rejected by a member-visible decision.
- accepted or rejected → pending on undo.
- pending, accepted or rejected → expired when either source or target is superseded by a correction/retraction.
- An expired or otherwise stale source/target is not resolvable or returned as a current suggestion.
**Source:** `backend/app/domains/knowledge/relationships.py:18-248`; `backend/app/domains/knowledge/models.py:58-101`.

## Idea and trip archival

**States:** active (not archived), archived (archived timestamp set)\
**Initial:** active\
**Transitions:**
- Creation → active.
- active → archived by the owner; archived records are excluded from normal lists and linked references.
- Archived records are not restored through the member API.
- Trip date edits append a history record in the same transaction; they do not change the trip's archival state.
**Source:** `backend/app/domains/ideas/service.py:244-247`; `backend/app/domains/trips/service.py:254-324`; `backend/app/api/v1/member.py:144-146,211-213`.

## Task

**States:** open, in_progress, completed, cancelled\
**Initial:** open\
**Transitions:**
- open → open, in_progress, completed or cancelled.
- in_progress → open, in_progress, completed or cancelled.
- completed → open or completed.
- cancelled → cancelled only.
- Assigning to another active family member requires an exact owner-bound confirmation containing the task title and assignee; a private assignment grants access only to that task.
- An owner can edit task details; an assignee can update only status. Cancellation is owner-only.
- A validated, unambiguous assistant `task.complete` action can move the resolved visible task to completed; its target receipt prevents replay from affecting another task.
**Source:** `backend/app/domains/tasks/service.py:19-24,198-214,307-330,390-400`; `backend/app/api/v1/schemas/tasks.py:16-58`; `backend/app/api/v1/member.py` task routes; `backend/app/domains/capture/actions.py:798-834`.

## Shopping item

**States:** active, purchased, removed\
**Initial:** active\
**Transitions:**
- Add → active.
- active → purchased by purchase.
- active or purchased → removed by removal.
- purchased or removed → active by undo, if no compatible active item already exists.
- Duplicate compatible additions return the existing active item without changing its quantity.
- A validated, unambiguous assistant `shopping.complete` action can move the resolved visible item to purchased; its target receipt prevents replay from affecting another item.
**Source:** `backend/app/domains/shopping/models.py:22-36`; `backend/app/domains/shopping/service.py:241-325,392-439`; `backend/app/api/v1/member.py:274-332`; `backend/app/domains/capture/actions.py:837-895`.

## Reminder and notification delivery

**Reminder states:** scheduled, completed, dismissed, cancelled\
**Initial:** scheduled\
**Transitions:**
- Creation → scheduled; one-shot and bounded daily/weekly recurrence are validated before persistence.
- scheduled → completed or dismissed by an owner action.
- A due occurrence is enqueued once with a stable occurrence key; quiet hours defer queue availability without changing the due instant.

**Delivery states:** pending, sent, suppressed, retrying, failed\
**Transitions:**
- Scheduling → pending.
- A leased worker sends generic data-only FCM concurrently to eligible devices within the bounded send timeout; delivery outcomes and invalid-token changes persist only while the worker still owns the lease.
- Permission denial → suppressed; retryable provider errors → retrying until the queue attempt limit, then failed; permanent/configuration failures → failed.
- Quiet-hour ends in a repeated local time resolve to the later valid instant so delivery cannot resume early.
- Expired worker leases are recovered by the bounded job queue; provider-accepted timeouts may produce at-least-once delivery.
**Source:** `backend/app/domains/notifications/{service,delivery,models}.py`; `backend/app/api/v1/notifications.py`.

## Assistant recipe draft

**States:** draft, not_saved, saved\
**Initial:** draft\
**Transitions:**
- A safe, bounded public-URL fetch or explicit recipe facts create an owner-private draft; missing ingredients/instructions remain draft and are never invented.
- Editing an incomplete/unconfirmed draft keeps it draft; exact confirmation freezes the complete payload and selected visibility.
- Owner editing a saved recipe reopens its private draft while retaining the Kitchen recipe ID/version; the exact confirmation names that target/version.
- Successful Kitchen create or version-matched edit → saved with the returned ID/version/URL.
- Missing Kitchen configuration, network failure or rejected edit → not_saved, retaining the exact private payload and prior Kitchen reference for retry.
- A stale-version edit → not_saved and blocks retry/edit until the owner explicitly requests a current Kitchen refresh. Successful refresh updates the reference version, retains the pending private payload, clears the old confirmation and returns the fetched Kitchen details; unavailable or unauthorized refresh leaves the draft and prior reference unchanged.
- The refreshed draft can only be sent through a new exact confirmation bound to the returned version; PATCH still uses `If-Match`, so a later concurrent update cannot be overwritten silently.
- Create retry reuses its stable idempotency key and payload; changing a confirmed payload conflicts rather than mutating the original request.
**Source:** `backend/app/domains/recipes/{fetch,service,client,models}.py`; `backend/app/domains/capture/actions.py`; `backend/app/api/v1/member.py`.

## Android enrollment

**States:** EnterName, Waiting, Finished, Approved\
**Initial:** EnterName\
**Transitions:**
- Successful submission → Waiting; submission errors return to EnterName with an error.
- Pending poll remains Waiting; approved with a session → Approved.
- Rejected, expired, cancelled or locally expired → Finished.
- Cancel while waiting → Finished; start-again from Finished → EnterName.
**Source:** `android/app/src/main/java/ru/miveralta/assistant/enrollment/EnrollmentController.kt:28-48,62,101-132,136-179`.

## Android capture queue

**States:** queued, uploading, sent, failed\
**Initial:** queued\
**Transitions:**
- Worker claims queued or uploading rows and marks them uploading.
- Successful send → sent.
- Cancellation, ended session or retryable failure → queued.
- Exhausted retries or other handled failures → failed.
- Explicit retry → queued.
**Source:** `android/app/src/main/java/ru/miveralta/assistant/capture/CaptureQueue.kt:20-29,53-58`; `android/app/src/main/java/ru/miveralta/assistant/capture/CaptureWorker.kt:29-63`.

## Android conversation view

**States:** loading, available, unavailable\
**Initial:** loading for the active enrolled device\
**Transitions:**
- Session restoration → loading, then available after fetching the current conversation and newest message page; the page is displayed chronologically.
- Available → loading during refresh/catch-up; successful catch-up by `after_seq` → available.
- A request failure → unavailable; retry → loading.
- Device owner change clears the prior conversation and starts loading for the new owner; no active owner clears the conversation.
- Capture processing status is polled only while the chat is lifecycle-started, for at most five attempts; leaving chat or backgrounding cancels collection.
**Source:** `android/app/src/main/java/ru/miveralta/assistant/conversation/ConversationRepository.kt:14-83`; `android/app/src/main/java/ru/miveralta/assistant/AppViewModel.kt:28-33,95-145`; `android/app/src/main/java/ru/miveralta/assistant/ui/ChatScreen.kt:61-`.

## Android inbox

**States:** loading, available, loading-more, unavailable\
**Initial:** loading when the Inbox destination opens for an enrolled device\
**Transitions:**
- Refresh loads pending interactions and the first relationship-suggestion page → available; a returned cursor makes another page available on demand.
- Load more uses the current cursor and appends distinct suggestions; another cursor keeps load-more available, null ends pagination → available.
- A request failure → unavailable while retaining already loaded rows; refresh retries from the first page.
- Successful interaction or relationship resolution refreshes the inbox.
- Device owner change cancels the in-flight inbox request and clears inbox state.
**Source:** `android/app/src/main/java/ru/miveralta/assistant/AppViewModel.kt:43-50,180-251`; `android/app/src/main/java/ru/miveralta/assistant/ui/InboxScreen.kt:77-95`; `backend/app/api/v1/member.py:101-122`.

## Android family-domain screens

**States:** empty, loading, loaded, loading-more, unavailable\
**Initial:** empty for a new owner or before the first screen refresh\
**Transitions:**
- A screen refresh → loading; a successful response with no rows → empty, otherwise → loaded.
- A loaded cursor page with a next cursor → loading-more on request; success appends the page and returns to loaded, retaining loading-more availability only when another cursor is returned.
- A failed load-more retains the rows and returns to loaded with an error; refresh retries from the first page.
- A request failure → unavailable while retaining any previously loaded rows.
- A successful mutation refreshes the server-authoritative list; a failed mutation records the error, refreshes the list, and rethrows the failure.
- Device owner change cancels in-flight domain reads and clears ideas, trips, tasks, shopping and family-member state.
**Source:** `android/app/src/main/java/ru/miveralta/assistant/AppViewModel.kt:70-200,296-341,430-480`.

## Android notification and recipe screens

**States:** loading, loaded, unavailable\
**Initial:** empty and scoped to the current device owner\
**Transitions:**
- Opening Notifications loads reminders, preferences and delivery history; each valid notification link is a distinct event, including repeated identical IDs, and requests history filtered by that target while moving its indicator through none/loading/found/not-found.
- Timezone and quiet-hour edits remain local until saved; push-disabled and permission-denied guidance are shown without disabling the rest of the app.
- Reminder actions use a fresh idempotency key.
- Permission denial registers a null token and leaves capture/chat usable; a granted permission registers the FCM token only when Firebase is configured.
- An opaque `miveralta://notification/{id}` link opens the authenticated, ID-filtered notification history view; the app does not trust a reminder title or ID as authorization.
- Opening Recipes loads only the current owner's drafts; editing an unconfirmed draft remains local/private until save, and confirmation creates an Inbox action.
- Retrying a `not_saved` draft refreshes its Kitchen reference/status; an explicit stale-edit refresh displays current Kitchen details beside the preserved draft and requires a fresh exact confirmation before PATCH. Search results are returned by the scoped Kitchen API.
- Owner change cancels reads and clears notification/recipe state.
**Source:** `android/app/src/main/java/ru/miveralta/assistant/{AppViewModel.kt,notifications/PushService.kt,ui/NotificationsScreen.kt,ui/RecipeStatusCard.kt}`.

## Google OAuth flow

**States:** pending, processing, ready, redeemed, expired\
**Initial:** pending\
**Transitions:**
- Starting authorization creates a pending flow bound to the active User and Device with an expiring, hashed state verifier.
- A matching unexpired provider callback moves pending → processing before server-side code exchange; state mismatch, replay or expiry is rejected.
- Code exchange and read-only identity/calendar discovery success or failure moves processing → ready and issues one expiring opaque callback code.
- The same authenticated User and Device redeem ready → redeemed once; a mismatched device/user or expired/replayed code is rejected.
**Source:** `backend/app/domains/google/{models,service}.py`; `backend/app/api/v1/google.py`.

## Google connection and calendar permissions

**Connection states:** connected, needs_reauth, disconnected, error, revocation_pending\
**Initial:** connected after successful server-side OAuth exchange and discovery\
**Transitions:**
- A successful refresh-token exchange or reauthorization creates/updates a connected provider identity.
- Provider `invalid_grant` or an undecryptable refresh token moves connected → needs_reauth, erases the unusable refresh token and disables all calendar sharing/action permissions.
- Owner disconnect disables sharing/actions immediately. With a decryptable token it moves to revocation_pending while the encrypted token is retained for provider revocation; success moves to disconnected and erases the token.
- A provider revocation failure keeps the connection in revocation_pending with sharing/actions disabled; retrying disconnect repeats revocation. Starting another OAuth connection is blocked until revocation succeeds.
- If no decryptable token is available, disconnect clears local credentials and moves directly to disconnected.
- Calendar discovery creates or refreshes calendars with sharing and action permissions disabled by default; only the connection owner may explicitly change these flags.
- Enabling actions is rejected unless the provider scope includes calendar event writes and Google reports calendar `writer` or `owner` access.
**Source:** `backend/app/domains/google/{models,service,client}.py`; `backend/app/api/v1/google.py`.

## Android Google integration screen

**States:** unloaded, loading, ready, unavailable\
**Initial:** unloaded for the active device owner\
**Transitions:**
- Opening the screen → loading; the app fetches integration status and refreshes calendar metadata for each connected account.
- Successful reads → ready with account and calendar state; a failed account refresh re-fetches status and retains cached calendars only while the account remains connected.
- A failed status re-fetch marks that account as error and clears its cached calendars; needs_reauth, disconnected, error, and revocation_pending accounts never retain calendar grants.
- A failed status request → unavailable with a retry action.
- Calendar sharing/action changes remain unchanged until the authenticated permission update succeeds; success replaces the displayed server state, and failure keeps the prior values.
- Disconnect requires explicit confirmation; revocation_pending offers an explicit retry-disconnect action using the same authenticated DELETE; success reloads status and connected calendars.
- A recognized OAuth callback moves the screen to the integration destination. Its completion code is removed from the Activity intent before one-use authenticated redemption; callback errors are shown without retaining provider error text.
**Source:** `android/app/src/main/java/ru/miveralta/assistant/{AppViewModel.kt,GoogleOAuthCallback.kt,ui/GoogleIntegrationScreen.kt}`.

## Privacy request

**States:** awaiting_confirmation, pending, processing, completed, expired, failed\
**Initial:** pending for export; awaiting_confirmation for deletion\
**Transitions:**
- A scoped, owner-bound idempotent request creates an export job or an exact-confirmation deletion request.
- awaiting_confirmation → pending only when the owner submits the matching confirmation digest; user deletion revokes device sessions immediately, while family deletion requires an administrator.
- pending → processing when a worker begins export or Assistant-data deletion. Before user/family deletion, the worker revokes stored Google refresh credentials; a provider failure preserves Assistant data and retries the request. Other retryable worker failures also preserve the request, while exhausted failures → failed.
- failed → pending only when an administrator explicitly retries the request; this clears the failure code and queues a fresh job, while the failed-request list remains family-scoped.
- Export processing → completed with a time-limited archive; retention cleanup → expired and removes the archive.
- Deletion processing → completed after Assistant records, derived data, and files are removed. Raw audio for processed and needs_review captures expires on the configured retention schedule; failed captures remain. Provider-owned records are not deleted; the confirmation response identifies known partner records that remain.
- Android Profile persists owner-bound opaque request IDs so export/deletion status can resume after restart. A failed or expired user deletion can be retried as a fresh request with a new idempotency key and final confirmation. User deletion requires a separate final confirmation, displays the returned partner-data list, and locks navigation until the user acknowledges the result and local sign-out completes; the encrypted deletion receipt survives session clearing/device revocation and is removed only after acknowledgment. If receipt persistence fails, the user must retry saving before acknowledging. The backend has already revoked devices, so the client does not poll after confirmation.
**Source:** `backend/app/domains/privacy/{service,processing,models}.py`; `backend/app/api/v1/{member,admin}.py`; `android/app/src/main/java/ru/miveralta/assistant/{AppViewModel.kt,PrivacyRequestStore.kt,ui/PrivacyScreen.kt}`.
