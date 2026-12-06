package ru.miveralta.assistant.api

import java.util.UUID
import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import ru.miveralta.assistant.api.model.DeviceInfo
import ru.miveralta.assistant.api.model.EnrollmentCreateRequest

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
}
