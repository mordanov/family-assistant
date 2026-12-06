package ru.miveralta.assistant.probe

import java.util.UUID
import kotlinx.coroutines.test.runTest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class ProbeClientTest {
    private val server = MockWebServer()
    private val probeId = UUID.fromString("23d842af-2a43-438a-bcba-cb303552788d")

    @Before fun start() = server.start()

    @After fun stop() = server.shutdown()

    private fun client() = ProbeClient(server.url("/").toString())

    @Test
    fun sendsBearerTokenAndProbeIdAndParsesReceipt() = runTest {
        server.enqueue(
            MockResponse().setHeader("Content-Type", "application/json").setBody(
                """{"probe_id":"$probeId","persisted_at":"2026-12-06T14:31:08.390568Z"}""",
            ),
        )

        val result = client().send("secret", probeId)

        val request = server.takeRequest()
        assertEquals("/api/v1/probe", request.path)
        assertEquals("Bearer secret", request.getHeader("Authorization"))
        assertEquals("""{"probe_id":"$probeId"}""", request.body.readUtf8())
        assertEquals(
            ProbeResult.Success(ProbeReceipt(probeId.toString(), "2026-12-06T14:31:08.390568Z")),
            result,
        )
    }

    @Test
    fun rejectedCredentialIsReadableAndNotRetryable() = runTest {
        server.enqueue(
            MockResponse().setResponseCode(401).setBody(
                """{"error":{"code":"unauthorized","message":"Invalid probe credential","request_id":"r-1"}}""",
            ),
        )

        val result = client().send("wrong", probeId) as ProbeResult.Failure

        assertEquals(false, result.retryable)
        assertTrue(result.message.contains("Invalid probe credential"))
        assertTrue(result.message.contains("r-1"))
    }

    @Test
    fun serverUnavailableIsRetryable() = runTest {
        server.enqueue(MockResponse().setResponseCode(503).setBody("not json"))

        val result = client().send("secret", probeId) as ProbeResult.Failure

        assertTrue(result.retryable)
    }

    @Test
    fun unreachableServerIsRetryable() = runTest {
        val unreachable = ProbeClient("http://127.0.0.1:1/")

        val result = unreachable.send("secret", probeId) as ProbeResult.Failure

        assertTrue(result.retryable)
    }
}
