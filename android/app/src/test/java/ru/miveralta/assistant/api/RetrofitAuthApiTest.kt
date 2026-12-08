package ru.miveralta.assistant.api

import java.util.UUID
import java.time.OffsetDateTime
import kotlinx.coroutines.runBlocking
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import ru.miveralta.assistant.api.model.DeviceInfo
import ru.miveralta.assistant.api.model.EnrollmentCreateRequest
import ru.miveralta.assistant.api.model.GoogleCalendarPermissions
import ru.miveralta.assistant.api.model.GoogleCalendarActionCreate
import ru.miveralta.assistant.api.model.GoogleCalendarActionOperation
import ru.miveralta.assistant.api.model.GoogleCalendarActionScope
import ru.miveralta.assistant.api.model.GoogleCalendarActionStatus
import ru.miveralta.assistant.api.model.GoogleCalendarEvent
import ru.miveralta.assistant.api.model.GoogleProviderStatus
import ru.miveralta.assistant.api.model.IdeaCreate
import ru.miveralta.assistant.api.model.MovieCategory
import ru.miveralta.assistant.api.model.MovieConfirmationStatus
import ru.miveralta.assistant.api.model.MovieSafeAddRequest
import ru.miveralta.assistant.api.model.PartnerDataProvider
import ru.miveralta.assistant.api.model.PrivacyOperation
import ru.miveralta.assistant.api.model.PrivacyRequestCreate
import ru.miveralta.assistant.api.model.PrivacyRequestStatus
import ru.miveralta.assistant.api.model.TMDBType
import ru.miveralta.assistant.api.model.PushDeviceRegistration
import ru.miveralta.assistant.api.model.PreparationItemPatch
import ru.miveralta.assistant.api.model.PreparationStatus
import ru.miveralta.assistant.api.model.RelationshipDecision
import ru.miveralta.assistant.api.model.ResolveRequest
import ru.miveralta.assistant.api.model.ReminderAction
import ru.miveralta.assistant.api.model.ShoppingItemCreate
import ru.miveralta.assistant.api.model.UnitConflictChoice

class RetrofitAuthApiTest {
    private val server = MockWebServer().apply { start() }
    private val api = RetrofitAuthApi(server.url("/").toString())

    @After
    fun tearDown() = server.shutdown()

    @Test
    fun createSendsIdempotencyKeyAndSnakeCaseBody() = runBlocking {
        server.enqueue(
            MockResponse().setResponseCode(201).setBody(
                """{"request_id":"00000000-0000-0000-0000-00000000000a","code":"1234-5678-9012",
                "polling_token":"p","expires_at":"2025-01-01T10:10:00Z","poll_interval_seconds":3}""",
            ),
        )
        val key = UUID.randomUUID()

        val challenge = api.createEnrollment(
            key,
            EnrollmentCreateRequest("Anna", DeviceInfo("Pixel", "android", "Android 14", "0.1.0")),
        )

        val request = server.takeRequest()
        assertEquals("/api/v1/auth/enrollment-requests", request.path)
        assertEquals(key.toString(), request.getHeader("Idempotency-Key"))
        assertTrue(request.body.readUtf8().contains("\"display_name\":\"Anna\""))
        assertEquals("1234-5678-9012", challenge.code)
    }

    @Test
    fun errorEnvelopeBecomesApiExceptionWithCodeAndRetryAfter() {
        server.enqueue(
            MockResponse().setResponseCode(429).setHeader("Retry-After", "42")
                .setBody("""{"error":{"code":"rate_limited","message":"Slow down","request_id":"r"}}"""),
        )

        val error = assertThrows(ApiException::class.java) {
            runBlocking { api.refresh("token") }
        }

        assertEquals(429, error.status)
        assertEquals("rate_limited", error.code)
        assertEquals(42L, error.retryAfterSeconds)
    }

    @Test
    fun noContentAnswersSucceedAndErrorsStillThrow() = runBlocking {
        server.enqueue(MockResponse().setResponseCode(204))
        server.enqueue(
            MockResponse().setResponseCode(401)
                .setBody("""{"error":{"code":"session_revoked","message":"x","request_id":"r"}}"""),
        )

        api.logout("access")
        assertEquals("Bearer access", server.takeRequest().getHeader("Authorization"))
        val error = runCatching { api.cancelEnrollment(UUID(0, 1), "poll") }.exceptionOrNull() as ApiException
        assertEquals("session_revoked", error.code)
    }

    @Test
    fun reminderActionsAndPermissionRevocationUseScopedMemberRoutes() = runBlocking {
        val reminderId = UUID.fromString("0193a1b2-0000-7000-8000-000000000030")
        val snooze = java.time.Instant.parse("2026-12-07T10:15:00Z")
        server.enqueue(
            MockResponse().setBody(
                """{"id":"$reminderId","title":"Take vitamins","due_at":"2026-12-07T10:15:00Z",
                   "timezone":"Europe/Madrid","recipient_type":"member","recipient_member_id":"00000000-0000-0000-0000-000000000001",
                   "status":"scheduled"}""".trimIndent(),
            ),
        )
        server.enqueue(
            MockResponse().setBody("""{"permission":"denied","status":"disabled"}"""),
        )

        api.actOnReminder(
            "access",
            reminderId,
            UUID.fromString("0193a1b2-0000-7000-8000-000000000031"),
            ReminderAction(action = "snooze", snoozeUntil = snooze),
        )
        api.registerPushDevice("access", PushDeviceRegistration(permission = "denied"))

        val action = server.takeRequest()
        assertEquals("/api/v1/reminders/$reminderId/actions", action.path)
        assertEquals("Bearer access", action.getHeader("Authorization"))
        assertEquals("0193a1b2-0000-7000-8000-000000000031", action.getHeader("Idempotency-Key"))
        assertTrue(action.body.readUtf8().contains("\"snooze_until\":\"2026-12-07T10:15:00Z\""))
        val registration = server.takeRequest()
        assertEquals("/api/v1/notifications/device-token", registration.path)
        assertEquals("Bearer access", registration.getHeader("Authorization"))
        assertTrue(registration.body.readUtf8().contains("\"permission\":\"denied\""))
    }

    @Test
    fun notificationHistoryFiltersByTheOpaqueDeepLinkId() = runBlocking {
        val notificationId = UUID.fromString("0193a1b2-0000-7000-8000-000000000030")
        server.enqueue(
            MockResponse().setBody(
                """{"items":[{"id":"0193a1b2-0000-7000-8000-000000000031",
                   "notification_id":"$notificationId",
                   "reminder_id":"0193a1b2-0000-7000-8000-000000000032",
                   "title":"Water plants","occurrence_at":"2026-12-07T10:00:00Z",
                   "status":"sent","failure_code":null,"sent_at":"2026-12-07T10:00:01Z"}],
                   "next_cursor":null}""".trimIndent(),
            ),
        )

        val page = api.notificationHistory("access", notificationId = notificationId)

        assertEquals(notificationId, page.items.single().notificationId)
        val request = server.takeRequest()
        assertEquals(
            "/api/v1/notifications?notification_id=$notificationId&limit=50",
            request.path,
        )
        assertEquals("Bearer access", request.getHeader("Authorization"))
    }

    @Test
    fun recipeRefreshReturnsCurrentKitchenDetailsFromTheOwnerScopedRoute() = runBlocking {
        val draftId = UUID.randomUUID()
        server.enqueue(
            MockResponse().setBody(
                """{"draft":{"id":"$draftId","recipe":{"title":"My private edit",
                   "ingredients":[{"name":"my ingredient"}],"instructions":["my step"],
                   "visibility":"private"},"title":"My private edit","source_url":null,
                   "visibility":"private","status":"draft","missing_fields":[],
                   "partner_recipe_id":91,"partner_version":5,
                   "partner_canonical_url":"https://kitchen.example/recipes/91","failure_code":null},
                   "current_recipe":{"reference":{"recipe_id":91,"version":5,"visibility":"family",
                   "canonical_url":"https://kitchen.example/recipes/91"},
                   "recipe":{"title":"Another member's update",
                   "ingredients":[{"name":"updated ingredient"}],
                   "instructions":["updated step"],"visibility":"family"}}}""".trimIndent(),
            ),
        )

        val result = api.refreshRecipeDraft("access", draftId)

        assertEquals(5, result.draft.partnerVersion)
        assertEquals("My private edit", result.draft.recipe.title)
        assertEquals("Another member's update", result.currentRecipe.recipe.title)
        assertEquals("updated ingredient", result.currentRecipe.recipe.ingredients.single().name)
        val request = server.takeRequest()
        assertEquals("/api/v1/recipe-drafts/$draftId/refresh", request.path)
        assertEquals("Bearer access", request.getHeader("Authorization"))
    }

    @Test
    fun movieSearchAndConfirmationUseOwnerScopedRoutesAndIdempotency() = runBlocking {
        val actionId = UUID.fromString("0193a1b2-0000-7000-8000-000000000042")
        val mediaId = UUID.fromString("0193a1b2-0000-7000-8000-000000000043")
        val digest = "a".repeat(64)
        val stageKey = UUID.fromString("0193a1b2-0000-7000-8000-000000000044")
        server.enqueue(
            MockResponse().setBody(
                """[{"candidate":{"tmdb_id":42,"tmdb_type":"movie","title":"Dune",
                   "year":2021,"overview":null,"poster_url":null},"existing":null}]""".trimIndent(),
            ),
        )
        server.enqueue(
            MockResponse().setResponseCode(201).setBody(
                """{"id":"$actionId","tmdb_id":42,"tmdb_type":"movie","category":"family_movie",
                   "cartoon_subtype":null,"status":"pending","action_digest":"$digest",
                   "expires_at":"2026-12-08T10:15:00Z","result":null,"failure_code":null}"""
                    .trimIndent(),
            ),
        )
        server.enqueue(
            MockResponse().setBody(
                """{"id":"$actionId","tmdb_id":42,"tmdb_type":"movie","category":"family_movie",
                   "cartoon_subtype":null,"status":"succeeded","action_digest":"$digest",
                   "expires_at":"2026-12-08T10:15:00Z",
                   "result":{"media_id":"$mediaId","created":true,
                   "canonical_url":"https://movies.example.test/media/$mediaId"},
                   "failure_code":null}""".trimIndent(),
            ),
        )
        server.enqueue(
            MockResponse().setBody(
                """{"id":"$actionId","tmdb_id":42,"tmdb_type":"movie","category":"family_movie",
                   "cartoon_subtype":null,"status":"cancelled","action_digest":"$digest",
                   "expires_at":"2026-12-08T10:15:00Z","result":null,"failure_code":null}"""
                    .trimIndent(),
            ),
        )

        val matches = api.searchMovies("access", "Dune", "en-US")
        val staged = api.createMovieConfirmation(
            "access",
            stageKey,
            MovieSafeAddRequest(42, TMDBType.MOVIE, MovieCategory.FAMILY_MOVIE),
        )
        val confirmed = api.resolveMovieConfirmation("access", actionId, digest)
        val cancelled = api.cancelMovieConfirmation("access", actionId)

        assertEquals(42, matches.single().candidate.tmdbId)
        assertEquals("Dune", matches.single().candidate.title)
        assertEquals(digest, staged.actionDigest)
        assertEquals(mediaId, confirmed.result?.mediaId)
        assertEquals(MovieConfirmationStatus.CANCELLED, cancelled.status)
        assertEquals("/api/v1/movies/search?q=Dune&language=en-US", server.takeRequest().path)
        val stage = server.takeRequest()
        assertEquals("/api/v1/movies/confirmations", stage.path)
        assertEquals("Bearer access", stage.getHeader("Authorization"))
        assertEquals(stageKey.toString(), stage.getHeader("Idempotency-Key"))
        assertTrue(stage.body.readUtf8().contains("\"tmdb_type\":\"movie\""))
        val resolve = server.takeRequest()
        assertEquals("/api/v1/movies/confirmations/$actionId/resolve", resolve.path)
        assertEquals("Bearer access", resolve.getHeader("Authorization"))
        assertTrue(resolve.body.readUtf8().contains("\"action_digest\":\"$digest\""))
        val cancel = server.takeRequest()
        assertEquals("/api/v1/movies/confirmations/$actionId", cancel.path)
        assertEquals("DELETE", cancel.method)
        assertEquals("Bearer access", cancel.getHeader("Authorization"))
    }

    @Test
    fun googleIntegrationUsesAuthenticatedRoutesAndRedeemsOpaqueCallbackCode() = runBlocking {
        val connectionId = UUID.fromString("0193a1b2-0000-7000-8000-000000000051")
        val calendarId = UUID.fromString("0193a1b2-0000-7000-8000-000000000052")
        server.enqueue(
            MockResponse().setBody(
                """{"authorization_url":"https://accounts.google.com/o/oauth2/v2/auth",
                   "expires_at":"2026-12-08T10:15:00Z"}""".trimIndent(),
            ),
        )
        server.enqueue(
            MockResponse().setBody(
                """{"id":"$connectionId","email":"anna@example.test","status":"connected",
                   "connected_at":"2026-12-08T10:00:00Z",
                   "calendars":[{"id":"$calendarId","summary":"Family","timezone":"Europe/Madrid",
                   "access_role":"writer","sharing_enabled":false,"actions_enabled":false,
                   "can_enable_actions":true}]}""".trimIndent(),
            ),
        )
        server.enqueue(
            MockResponse().setBody(
                """{"provider":"google","status":"connected","connections":[
                   {"id":"$connectionId","email":"anna@example.test","status":"connected",
                   "connected_at":"2026-12-08T10:00:00Z"}]}""".trimIndent(),
            ),
        )
        server.enqueue(
            MockResponse().setBody(
                """[{"id":"$calendarId","summary":"Family","timezone":"Europe/Madrid",
                   "access_role":"writer","sharing_enabled":false,"actions_enabled":false,
                   "can_enable_actions":true}]""".trimIndent(),
            ),
        )
        server.enqueue(
            MockResponse().setBody(
                """{"id":"$calendarId","summary":"Family","timezone":"Europe/Madrid",
                   "access_role":"writer","sharing_enabled":true,"actions_enabled":true,
                   "can_enable_actions":true}""".trimIndent(),
            ),
        )
        server.enqueue(MockResponse().setResponseCode(204))

        val start = api.googleConnect("access")
        val redeemed = api.redeemGoogleCallback("access", "opaque-one-use-code")
        val status = api.googleIntegrationStatus("access")
        val calendars = api.refreshGoogleCalendars("access", connectionId)
        val updated = api.updateGoogleCalendarPermissions(
            "access",
            calendarId,
            GoogleCalendarPermissions(sharingEnabled = true, actionsEnabled = true),
        )
        api.disconnectGoogleConnection("access", connectionId)

        assertEquals("https://accounts.google.com/o/oauth2/v2/auth", start.authorizationUrl)
        assertEquals("anna@example.test", redeemed.email)
        assertEquals(GoogleProviderStatus.CONNECTED, status.status)
        assertEquals(calendarId, calendars.single().id)
        assertTrue(updated.actionsEnabled)

        val connectRequest = server.takeRequest()
        assertEquals("/api/v1/integrations/google/connect", connectRequest.path)
        assertEquals("Bearer access", connectRequest.getHeader("Authorization"))
        assertEquals("POST", connectRequest.method)
        val redeemRequest = server.takeRequest()
        assertEquals("/api/v1/integrations/google/callback/redeem", redeemRequest.path)
        assertEquals("Bearer access", redeemRequest.getHeader("Authorization"))
        assertTrue(redeemRequest.body.readUtf8().contains("\"code\":\"opaque-one-use-code\""))
        val statusRequest = server.takeRequest()
        assertEquals("/api/v1/integrations/google/status", statusRequest.path)
        val refreshRequest = server.takeRequest()
        assertEquals(
            "/api/v1/integrations/google/connections/$connectionId/refresh-calendars",
            refreshRequest.path,
        )
        val permissionRequest = server.takeRequest()
        assertEquals("/api/v1/integrations/google/calendars/$calendarId", permissionRequest.path)
        assertEquals("PATCH", permissionRequest.method)
        val permissionsBody = permissionRequest.body.readUtf8()
        assertTrue(permissionsBody.contains("\"sharing_enabled\":true"))
        assertTrue(permissionsBody.contains("\"actions_enabled\":true"))
        val disconnectRequest = server.takeRequest()
        assertEquals("/api/v1/integrations/google/connections/$connectionId", disconnectRequest.path)
        assertEquals("DELETE", disconnectRequest.method)
    }

    @Test
    fun googleCalendarSearchAndConfirmedActionUseScopedRoutesAndPreserveLocalOffset() = runBlocking {
        val calendarId = UUID.fromString("0193a1b2-0000-7000-8000-000000000052")
        val actionId = UUID.fromString("0193a1b2-0000-7000-8000-000000000053")
        val digest = "b".repeat(64)
        server.enqueue(
            MockResponse().setBody(
                """[{"event_id":"lesson-1","summary":"Piano lesson",
                   "start_at":"2027-01-02T10:00:00+01:00","end_at":"2027-01-02T11:00:00+01:00",
                   "timezone":"Europe/Madrid","etag":"\"lesson-etag\"",
                   "recurring_event_id":null,"all_day":false}]""".trimIndent(),
            ),
        )
        val actionResponse = """{"id":"$actionId","operation":"create","status":"pending",
            "action_digest":"$digest","expires_at":"2027-01-02T09:00:00Z",
            "calendar":{"id":"$calendarId","summary":"Family","timezone":"Europe/Madrid",
            "access_role":"writer","sharing_enabled":false,"actions_enabled":true,
            "can_enable_actions":true},"scope":"occurrence","before_event":null,
            "proposed_summary":"Music lesson","proposed_start_at":"2027-01-02T12:00:00+01:00",
            "proposed_end_at":"2027-01-02T13:00:00+01:00","proposed_timezone":"Europe/Madrid",
            "conflicts":[],"result_event":null,"failure_code":null}""".trimIndent()
        server.enqueue(MockResponse().setResponseCode(201).setBody(actionResponse))
        server.enqueue(
            MockResponse().setBody(actionResponse.replace("\"pending\"", "\"succeeded\"")),
        )

        val events = api.googleCalendarEvents(
            "access",
            calendarId,
            OffsetDateTime.parse("2027-01-02T00:00:00+01:00"),
            OffsetDateTime.parse("2027-01-03T00:00:00+01:00"),
            "Piano",
        )
        val staged = api.createGoogleCalendarAction(
            "access",
            UUID.fromString("0193a1b2-0000-7000-8000-000000000054"),
            GoogleCalendarActionCreate(
                calendarId = calendarId,
                operation = GoogleCalendarActionOperation.CREATE,
                scope = GoogleCalendarActionScope.OCCURRENCE,
                summary = "Music lesson",
                startAt = OffsetDateTime.parse("2027-01-02T12:00:00+01:00"),
                endAt = OffsetDateTime.parse("2027-01-02T13:00:00+01:00"),
                timezone = "Europe/Madrid",
            ),
        )
        val confirmed = api.resolveGoogleCalendarAction("access", actionId, digest)

        assertEquals("Piano lesson", events.single().summary)
        assertEquals("+01:00", events.single().startAt.offset.toString())
        assertEquals(GoogleCalendarActionStatus.PENDING, staged.status)
        assertEquals(GoogleCalendarActionStatus.SUCCEEDED, confirmed.status)
        val search = server.takeRequest()
        assertEquals("/api/v1/integrations/google/calendars/$calendarId/events", search.requestUrl?.encodedPath)
        assertEquals("2027-01-02T00:00+01:00", search.requestUrl?.queryParameter("time_min"))
        assertEquals("Piano", search.requestUrl?.queryParameter("q"))
        assertEquals("Bearer access", search.getHeader("Authorization"))
        val create = server.takeRequest()
        assertEquals("/api/v1/integrations/google/calendar-actions", create.requestUrl?.encodedPath)
        assertEquals("Bearer access", create.getHeader("Authorization"))
        assertEquals(
            "0193a1b2-0000-7000-8000-000000000054",
            create.getHeader("Idempotency-Key"),
        )
        assertTrue(create.body.readUtf8().contains("\"start_at\":\"2027-01-02T12:00:00+01:00\""))
        val resolve = server.takeRequest()
        assertEquals(
            "/api/v1/integrations/google/calendar-actions/$actionId/resolve",
            resolve.requestUrl?.encodedPath,
        )
        assertTrue(resolve.body.readUtf8().contains("\"action_digest\":\"$digest\""))
    }

    @Test
    fun captureTransportUsesTheServerMultipartFieldsAndDecodesRedactedHistory() = runBlocking {
        val key = UUID.randomUUID().toString()
        server.enqueue(MockResponse().setResponseCode(201).setBody("""
            {"id":"0193a1b2-0000-7000-8000-000000000030","kind":"file","media_type":"text/plain",
             "size_bytes":3,"created_at":"2026-12-06T17:00:00Z"}
        """.trimIndent()))
        server.enqueue(MockResponse().setBody("""
            {"items":[{"id":"0193a1b2-0000-7000-8000-000000000020","conversation_id":null,
             "source":"chat_text","original":{"text":"Shared note","url":null,"attachments":[]},
             "status":"received","visibility":"family","client_created_at":"2026-12-06T17:00:00Z",
             "created_at":"2026-12-06T17:00:00Z","updated_at":"2026-12-06T17:00:00Z"}],"next_cursor":"next"}
        """.trimIndent()))
        val plain = "text/plain".toMediaType()
        val attachment = api.upload(
            "access", key, "file".toRequestBody(plain),
            MultipartBody.Part.createFormData("file", "original.txt", "abc".toRequestBody(plain)),
        )
        val history = api.captures("access", "cursor")

        assertEquals(3L, attachment.sizeBytes)
        val upload = server.takeRequest()
        assertEquals("/api/v1/attachments", upload.path)
        assertEquals("Bearer access", upload.getHeader("Authorization"))
        assertEquals(key, upload.getHeader("Idempotency-Key"))
        val multipart = upload.body.readUtf8()
        assertTrue(multipart.contains("name=\"kind\"") && multipart.contains("\r\nfile\r\n"))
        assertTrue(multipart.contains("name=\"file\"; filename=\"original.txt\"") && multipart.contains("\r\nabc\r\n"))
        assertEquals("/api/v1/captures?cursor=cursor", server.takeRequest().path)
        assertEquals("next", history.nextCursor)
        assertNull(history.items.single().conversationId)
        assertEquals("Shared note", history.items.single().original.text)
    }

    @Test
    fun conversationCatchUpInteractionsAndSearchUseMemberScopedWireContracts() = runBlocking {
        val conversationId = "0193a1b2-0000-7000-8000-000000000040"
        val messageId = "0193a1b2-0000-7000-8000-000000000041"
        val interactionId = "0193a1b2-0000-7000-8000-000000000042"
        val captureId = "0193a1b2-0000-7000-8000-000000000043"
        server.enqueue(
            MockResponse().setBody(
                """{"id":"$conversationId","started_at":"2026-12-07T10:00:00Z",
                   "last_message_at":"2026-12-07T10:01:00Z","last_seq":4}""".trimIndent(),
            ),
        )
        server.enqueue(
            MockResponse().setBody(
                """{"items":[{"id":"$messageId","conversation_id":"$conversationId","seq":4,
                   "role":"user","created_at":"2026-12-07T10:01:00Z","text":"Later message",
                   "capture_id":"$captureId","results":[],"interaction":null}],"next_cursor":null}"""
                    .trimIndent(),
            ),
        )
        server.enqueue(MockResponse().setBody("""{"items":[],"next_cursor":null}"""))
        server.enqueue(
            MockResponse().setBody(
                """{"id":"$interactionId","conversation_id":"$conversationId",
                   "type":"clarification","status":"resolved","prompt":"Which trip?",
                   "options":[],"proposed_action":null,"resolution":null,
                   "created_at":"2026-12-07T10:00:00Z","expires_at":"2026-12-08T10:00:00Z"}"""
                    .trimIndent(),
            ),
        )
        server.enqueue(
            MockResponse().setBody(
                """{"items":[{"capture_id":"$captureId","title":"Weekend trip",
                   "snippet":"Weekend trip to Madrid","score":0.8,
                   "created_at":"2026-12-07T10:00:00Z",
                   "record":{"type":"capture","id":"$captureId","title":"Weekend trip"},
                   "related":[{"type":"capture","id":"$messageId","title":"Planning note"}]}],
                   "next_cursor":null}""".trimIndent(),
            ),
        )
        val relationshipId = "0193a1b2-0000-7000-8000-000000000045"
        val relationshipResponse =
            """{"id":"$relationshipId",
               "source":{"type":"capture","id":"$captureId","title":"Weekend trip"},
               "target":{"type":"capture","id":"$messageId","title":"Planning note"},
               "relation_type":"related_to","rationale":"Both mention the same trip",
               "confidence":0.97,"provenance":"ai_inferred","model":"test-model",
               "prompt_version":"v1","status":"accepted","source_seq":3,"target_seq":4,
               "created_at":"2026-12-07T10:00:00Z",
               "resolved_at":"2026-12-07T10:02:00Z"}""".trimIndent()
        server.enqueue(
            MockResponse().setBody(
                """{"items":[${relationshipResponse.replace("\n", "")}],"next_cursor":null}""",
            ),
        )
        server.enqueue(MockResponse().setBody(relationshipResponse))

        val conversation = api.currentConversation("access")
        val messages = api.messages("access", UUID.fromString(conversationId), afterSeq = 3, limit = 50)
        val interactions = api.interactions("access", status = "pending", limit = 50)
        val resolved = api.resolveInteraction(
            "access",
            UUID.fromString(interactionId),
            UUID.fromString("0193a1b2-0000-7000-8000-000000000044"),
            ResolveRequest.Confirm("exact-digest"),
        )
        val results = api.search("access", q = "weekend & trip", limit = 10)
        val suggestions = api.relationshipSuggestions(
            "access",
            status = "pending",
            limit = 50,
            cursor = "next-page",
        )
        val suggestion = api.resolveRelationship(
            "access",
            UUID.fromString(relationshipId),
            decision = RelationshipDecision.ACCEPT,
        )

        assertEquals(4L, conversation.lastSeq)
        assertEquals(4L, messages.items.single().seq)
        assertTrue(interactions.items.isEmpty())
        assertEquals("resolved", resolved.status.name.lowercase())
        assertEquals(captureId, results.items.single().captureId.toString())
        assertEquals("Planning note", results.items.single().related.single().title)
        assertEquals("accepted", suggestions.items.single().status.name.lowercase())
        assertEquals("accepted", suggestion.status.name.lowercase())

        val current = server.takeRequest()
        assertEquals("/api/v1/conversations/current", current.path)
        assertEquals("Bearer access", current.getHeader("Authorization"))
        val catchUp = server.takeRequest()
        assertEquals(
            "/api/v1/conversations/$conversationId/messages?after_seq=3&limit=50",
            catchUp.path,
        )
        assertEquals("Bearer access", catchUp.getHeader("Authorization"))
        val inbox = server.takeRequest()
        assertEquals("/api/v1/interactions?status=pending&limit=50", inbox.path)
        assertEquals("Bearer access", inbox.getHeader("Authorization"))
        val resolution = server.takeRequest()
        assertEquals(
            "/api/v1/interactions/$interactionId/resolve",
            resolution.path,
        )
        assertEquals(
            "0193a1b2-0000-7000-8000-000000000044",
            resolution.getHeader("Idempotency-Key"),
        )
        assertEquals("Bearer access", resolution.getHeader("Authorization"))
        assertEquals(
            """{"type":"confirm","action_digest":"exact-digest"}""",
            resolution.body.readUtf8(),
        )
        val search = server.takeRequest()
        assertEquals("GET", search.method)
        assertEquals("Bearer access", search.getHeader("Authorization"))
        assertTrue(search.path!!.startsWith("/api/v1/search?"))
        assertTrue(search.path!!.contains("q=weekend%20%26%20trip"))
        assertTrue(search.path!!.contains("limit=10"))
        val relationshipList = server.takeRequest()
        assertEquals(
            "/api/v1/knowledge/relationships?status=pending&limit=50&cursor=next-page",
            relationshipList.path,
        )
        assertEquals("Bearer access", relationshipList.getHeader("Authorization"))
        val relationshipResolve = server.takeRequest()
        assertEquals(
            "/api/v1/knowledge/relationships/$relationshipId/resolve",
            relationshipResolve.path,
        )
        assertEquals("Bearer access", relationshipResolve.getHeader("Authorization"))
        assertEquals("""{"decision":"accept"}""", relationshipResolve.body.readUtf8())
    }

    @Test
    fun captureStatusLookupUsesTheAuthenticatedMemberEndpoint() = runBlocking {
        val captureId = UUID.fromString("0193a1b2-0000-7000-8000-000000000046")
        server.enqueue(
            MockResponse().setBody(
                """{"id":"$captureId","conversation_id":null,"source":"chat_text",
                   "original":{"text":"A note","url":null,"attachments":[]},"transcript":null,
                   "status":"processing","visibility":"family","failure":null,
                   "client_created_at":"2026-12-07T10:00:00Z",
                   "created_at":"2026-12-07T10:00:00Z","updated_at":"2026-12-07T10:00:00Z"}"""
                    .trimIndent(),
            ),
        )

        val capture = api.getCapture("access", captureId)

        assertEquals(captureId, capture.id)
        assertEquals("processing", capture.status.name.lowercase())
        val request = server.takeRequest()
        assertEquals("/api/v1/captures/$captureId", request.path)
        assertEquals("Bearer access", request.getHeader("Authorization"))
    }

    @Test
    fun ideaCreateUsesAuthenticatedMemberEndpointAndIdempotencyKey() = runBlocking {
        val id = UUID.fromString("0193a1b2-0000-7000-8000-000000000050")
        val key = UUID.fromString("0193a1b2-0000-7000-8000-000000000051")
        server.enqueue(
            MockResponse().setResponseCode(201).setBody(
                """{"id":"$id","title":"Weekend trip","description":null,"visibility":"family",
                   "tags":[],"source_captures":[],"trips":[],"tasks":[],
                   "created_at":"2026-12-07T10:00:00Z","updated_at":"2026-12-07T10:00:00Z"}"""
                    .trimIndent(),
            ),
        )

        val idea = api.createIdea("access", key, IdeaCreate(title = "Weekend trip"))

        assertEquals(id, idea.id)
        val request = server.takeRequest()
        assertEquals("/api/v1/ideas", request.path)
        assertEquals("Bearer access", request.getHeader("Authorization"))
        assertEquals(key.toString(), request.getHeader("Idempotency-Key"))
        assertTrue(request.body.readUtf8().contains("\"title\":\"Weekend trip\""))
    }

    @Test
    fun domainListsUseAuthenticatedMemberEndpoints() = runBlocking {
        server.enqueue(
            MockResponse().setBody(
                """[{"id":"0193a1b2-0000-7000-8000-000000000060","display_name":"Mia"}]""",
            ),
        )
        repeat(3) { server.enqueue(MockResponse().setBody("""{"items":[],"next_cursor":null}""")) }
        server.enqueue(
            MockResponse().setBody(
                """{"id":"0193a1b2-0000-7000-8000-000000000061","name":"Family shopping",
                   "items":[],"next_cursor":null}""",
            ),
        )

        assertEquals("Mia", api.familyMembers("access").single().displayName)
        assertTrue(api.ideas("access", limit = 20, query = "fennel").items.isEmpty())
        assertTrue(api.trips("access", limit = 20, query = "Russia").items.isEmpty())
        assertTrue(api.tasks("access", limit = 20).items.isEmpty())
        assertEquals("Family shopping", api.shoppingList("access", limit = 2).name)

        val requests = List(5) { server.takeRequest() }
        assertEquals("/api/v1/families/current/members", requests[0].path)
        assertEquals("/api/v1/ideas?limit=20&q=fennel", requests[1].path)
        assertEquals("/api/v1/trips?limit=20&q=Russia", requests[2].path)
        assertEquals("/api/v1/tasks?limit=20", requests[3].path)
        assertEquals("/api/v1/shopping?limit=2", requests[4].path)
        assertTrue(requests.all { it.getHeader("Authorization") == "Bearer access" })
    }

    @Test
    fun shoppingAddSendsExplicitUnitChoiceAndIdempotencyKey() = runBlocking {
        val itemId = UUID.fromString("0193a1b2-0000-7000-8000-000000000062")
        val key = UUID.fromString("0193a1b2-0000-7000-8000-000000000063")
        server.enqueue(
            MockResponse().setResponseCode(201).setBody(
                """{"id":"$itemId","name":"milk","quantity":"2","unit":"bottle",
                   "category":null,"status":"active","visibility":"family","source_capture":null,
                   "added_by":"0193a1b2-0000-7000-8000-000000000060",
                   "created_at":"2026-12-07T10:00:00Z","updated_at":"2026-12-07T10:00:00Z"}""",
            ),
        )

        val item = api.addShoppingItem(
            "access",
            key,
            ShoppingItemCreate(
                name = "milk",
                quantity = "2",
                unit = "bottle",
                unitConflictChoice = UnitConflictChoice.KEEP_SEPARATE,
            ),
        )

        assertEquals(itemId, item.id)
        val request = server.takeRequest()
        assertEquals("/api/v1/shopping/items", request.path)
        assertEquals("Bearer access", request.getHeader("Authorization"))
        assertEquals(key.toString(), request.getHeader("Idempotency-Key"))
        assertTrue(request.body.readUtf8().contains("\"unit_conflict_choice\":\"keep_separate\""))
    }

    @Test
    fun domainDetailsAndPreparationStatusUseAuthenticatedMemberEndpoints() = runBlocking {
        val ideaId = UUID.fromString("0193a1b2-0000-7000-8000-000000000070")
        val tripId = UUID.fromString("0193a1b2-0000-7000-8000-000000000071")
        val itemId = UUID.fromString("0193a1b2-0000-7000-8000-000000000072")
        val taskId = UUID.fromString("0193a1b2-0000-7000-8000-000000000073")
        server.enqueue(MockResponse().setBody(
            """{"id":"$ideaId","title":"Weekend","description":null,"visibility":"family",
               "tags":[],"source_captures":[],"trips":[],"tasks":[],
               "created_at":"2026-12-07T10:00:00Z","updated_at":"2026-12-07T10:00:00Z"}""",
        ))
        server.enqueue(MockResponse().setBody(
            """{"id":"$tripId","destination":"Madrid","start_date":null,"end_date":null,
               "visibility":"family","participants":[],"preparation_items":[],"ideas":[],"tasks":[],
               "source_captures":[],"created_at":"2026-12-07T10:00:00Z",
               "updated_at":"2026-12-07T10:00:00Z"}""",
        ))
        server.enqueue(MockResponse().setBody(
            """{"id":"$itemId","name":"Passport","status":"packed"}""",
        ))
        server.enqueue(MockResponse().setBody(
            """{"id":"$taskId","can_edit":true,"can_update_status":true,"title":"Book hotel","description":null,"due_date":null,"due_at":null,
               "due_timezone":null,"temporal_phrase":null,"temporal_resolution_version":null,
               "priority":"normal","visibility":"private","assignee_id":null,"status":"open",
               "source_captures":[],"topics":[],"ideas":[],"trips":[],
               "created_at":"2026-12-07T10:00:00Z","updated_at":"2026-12-07T10:00:00Z"}""",
        ))

        assertEquals(ideaId, api.getIdea("access", ideaId).id)
        assertEquals(tripId, api.getTrip("access", tripId).id)
        assertEquals(
            PreparationStatus.PACKED,
            api.updateTripPreparationItem(
                "access",
                tripId,
                itemId,
                PreparationItemPatch(PreparationStatus.PACKED),
            ).status,
        )
        assertEquals(taskId, api.getTask("access", taskId).id)

        val requests = List(4) { server.takeRequest() }
        assertEquals("/api/v1/ideas/$ideaId", requests[0].path)
        assertEquals("/api/v1/trips/$tripId", requests[1].path)
        assertEquals("/api/v1/trips/$tripId/preparation/$itemId", requests[2].path)
        assertEquals("PATCH", requests[2].method)
        assertEquals("""{"status":"packed"}""", requests[2].body.readUtf8())
        assertEquals("/api/v1/tasks/$taskId", requests[3].path)
        assertTrue(requests.all { it.getHeader("Authorization") == "Bearer access" })
    }

    @Test
    fun privacyUsageExportAndDeletionUseAuthenticatedMemberEndpoints() = runBlocking {
        val exportId = UUID.fromString("0193a1b2-0000-7000-8000-000000000080")
        val deletionId = UUID.fromString("0193a1b2-0000-7000-8000-000000000081")
        val exportKey = UUID.fromString("0193a1b2-0000-7000-8000-000000000082")
        val deletionKey = UUID.fromString("0193a1b2-0000-7000-8000-000000000083")
        val digest = "a".repeat(64)
        server.enqueue(
            MockResponse().setBody(
                """{"user_bytes":7,"user_budget_bytes":100,"family_bytes":12,
                   "family_budget_bytes":200}""",
            ),
        )
        server.enqueue(
            MockResponse().setResponseCode(202).setBody(
                """{"id":"$exportId","operation":"export","scope":"user","status":"pending",
                   "action_digest":null,"failure_code":null,"partner_data_remaining":[],
                   "created_at":"2026-12-08T10:00:00Z","completed_at":null}""",
            ),
        )
        server.enqueue(
            MockResponse().setBody(
                """{"id":"$exportId","operation":"export","scope":"user","status":"completed",
                   "action_digest":null,"failure_code":null,"partner_data_remaining":[],
                   "created_at":"2026-12-08T10:00:00Z","completed_at":"2026-12-08T10:01:00Z"}""",
            ),
        )
        server.enqueue(MockResponse().setHeader("Content-Type", "application/zip").setBody("archive"))
        server.enqueue(
            MockResponse().setResponseCode(202).setBody(
                """{"id":"$deletionId","operation":"delete","scope":"user",
                   "status":"awaiting_confirmation","action_digest":"$digest","failure_code":null,
                   "partner_data_remaining":[],"created_at":"2026-12-08T10:02:00Z",
                   "completed_at":null}""",
            ),
        )
        server.enqueue(
            MockResponse().setResponseCode(202).setBody(
                """{"id":"$deletionId","operation":"delete","scope":"user","status":"pending",
                   "action_digest":"$digest","failure_code":null,"partner_data_remaining":["movies"],
                   "created_at":"2026-12-08T10:02:00Z","completed_at":null}""",
            ),
        )

        val usage = api.privacyUsage("access")
        val export = api.createPrivacyRequest(
            "access",
            exportKey,
            PrivacyRequestCreate(operation = PrivacyOperation.EXPORT),
        )
        val readyExport = api.privacyRequest("access", exportId)
        val archive = api.downloadPrivacyExport("access", exportId).string()
        val deletion = api.createPrivacyRequest(
            "access",
            deletionKey,
            PrivacyRequestCreate(operation = PrivacyOperation.DELETE),
        )
        val confirmedDeletion = api.confirmPrivacyDeletion("access", deletionId, digest)

        assertEquals(7L, usage.userBytes)
        assertEquals(PrivacyRequestStatus.PENDING, export.status)
        assertEquals(PrivacyRequestStatus.COMPLETED, readyExport.status)
        assertEquals("archive", archive)
        assertEquals(PrivacyRequestStatus.AWAITING_CONFIRMATION, deletion.status)
        assertEquals(listOf(PartnerDataProvider.MOVIES), confirmedDeletion.partnerDataRemaining)

        val requests = List(6) { server.takeRequest() }
        assertEquals("/api/v1/privacy/usage", requests[0].path)
        assertEquals("/api/v1/privacy/requests", requests[1].path)
        assertEquals(exportKey.toString(), requests[1].getHeader("Idempotency-Key"))
        assertTrue(requests[1].body.readUtf8().contains("\"operation\":\"export\""))
        assertEquals("/api/v1/privacy/requests/$exportId", requests[2].path)
        assertEquals("/api/v1/privacy/requests/$exportId/download", requests[3].path)
        assertEquals("/api/v1/privacy/requests", requests[4].path)
        assertEquals(deletionKey.toString(), requests[4].getHeader("Idempotency-Key"))
        assertEquals("/api/v1/privacy/requests/$deletionId/confirm", requests[5].path)
        assertTrue(requests[5].body.readUtf8().contains("\"action_digest\":\"$digest\""))
        assertTrue(requests.all { it.getHeader("Authorization") == "Bearer access" })
    }
}
