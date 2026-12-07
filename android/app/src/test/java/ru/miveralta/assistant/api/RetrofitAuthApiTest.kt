package ru.miveralta.assistant.api

import java.util.UUID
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
import ru.miveralta.assistant.api.model.RelationshipDecision
import ru.miveralta.assistant.api.model.ResolveRequest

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
}
