package ru.miveralta.assistant.enrollment

import java.io.IOException
import java.util.UUID
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Test
import ru.miveralta.assistant.api.ApiException
import ru.miveralta.assistant.api.model.DeviceInfo
import ru.miveralta.assistant.api.model.EnrollmentStatus
import ru.miveralta.assistant.api.model.EnrollmentStatusResponse
import ru.miveralta.assistant.session.InMemorySessionStore
import ru.miveralta.assistant.session.PendingEnrollment
import ru.miveralta.assistant.session.SessionManager
import ru.miveralta.assistant.session.StoredCredentials
import ru.miveralta.assistant.testing.FakeAuthApi
import ru.miveralta.assistant.testing.T0
import ru.miveralta.assistant.testing.challenge
import ru.miveralta.assistant.testing.session

@OptIn(ExperimentalCoroutinesApi::class)
class EnrollmentControllerTest {
    private val api = FakeAuthApi()
    private val store = InMemorySessionStore()
    private val sessions = SessionManager(api, store, now = { T0 })
    private val device = DeviceInfo("Pixel 8", "android", "Android 14", "0.1.0")
    private var keys = 0L

    private fun TestScope.controller() = EnrollmentController(
        api, store, sessions, device, backgroundScope, now = { T0 }, newKey = { UUID(1, ++keys) },
    )

    private fun status(s: EnrollmentStatus, withSession: Boolean = false) = EnrollmentStatusResponse(
        status = s,
        expiresAt = T0.plusSeconds(600),
        pollIntervalSeconds = if (s == EnrollmentStatus.PENDING) 3 else null,
        session = if (withSession) session() else null,
    )

    private fun TestScope.enterAndSubmit(c: EnrollmentController, name: String = "Anna") {
        c.onNameChange(name)
        c.submit()
        runCurrent()
    }

    @Test
    fun approvedRequestStoresTheSessionAndClearsThePendingRequest() = runTest {
        api.createAnswers += { challenge() }
        api.statusAnswers += { status(EnrollmentStatus.PENDING) }
        api.statusAnswers += { status(EnrollmentStatus.APPROVED, withSession = true) }
        val c = controller()

        enterAndSubmit(c, "  Anna ")
        assertEquals(EnrollmentState.Waiting("1234-5678-9012", T0.plusSeconds(600)), c.state.value)
        assertEquals("Anna", api.createBodies.single().displayName)
        assertEquals("poll-1", store.load().pending?.pollingToken)

        advanceTimeBy(3_001)
        assertEquals(1, api.statusCalls)
        advanceTimeBy(3_001)

        assertEquals(EnrollmentState.Approved, c.state.value)
        assertEquals(session(), sessions.session.value)
        assertEquals(StoredCredentials(session = session()), store.load())
    }

    @Test
    fun retryAfterNetworkFailureReusesTheIdempotencyKeyUntilTheNameChanges() = runTest {
        api.createAnswers += { throw IOException("offline") }
        api.createAnswers += { throw IOException("offline") }
        api.createAnswers += { challenge() }
        val c = controller()

        enterAndSubmit(c)
        assertEquals(EnrollmentState.EnterName("Anna", error = SubmitError.NETWORK), c.state.value)
        c.submit()
        runCurrent()
        assertEquals(api.createKeys[0], api.createKeys[1])

        c.onNameChange("Anya")
        c.submit()
        runCurrent()
        assertNotEquals(api.createKeys[1], api.createKeys[2])
    }

    @Test
    fun rateLimitedSubmissionShowsTheReason() = runTest {
        api.createAnswers += { throw ApiException(429, "rate_limited", 60) }
        val c = controller()

        enterAndSubmit(c)

        assertEquals(EnrollmentState.EnterName("Anna", error = SubmitError.RATE_LIMITED), c.state.value)
    }

    @Test
    fun networkLossWhileWaitingShowsOfflineAndRecovers() = runTest {
        api.createAnswers += { challenge() }
        api.statusAnswers += { throw IOException("offline") }
        api.statusAnswers += { status(EnrollmentStatus.PENDING) }
        val c = controller()
        enterAndSubmit(c)

        advanceTimeBy(3_001)
        assertEquals(true, (c.state.value as EnrollmentState.Waiting).offline)

        advanceTimeBy(5_000)
        assertEquals("backs off instead of polling every 3 s", 1, api.statusCalls)
        advanceTimeBy(1_100)
        assertEquals(2, api.statusCalls)
        assertEquals(false, (c.state.value as EnrollmentState.Waiting).offline)
    }

    @Test
    fun rejectionEndsTheRequestAndStartAgainKeepsTheName() = runTest {
        api.createAnswers += { challenge() }
        api.statusAnswers += { status(EnrollmentStatus.REJECTED) }
        val c = controller()
        enterAndSubmit(c)

        advanceTimeBy(3_001)
        assertEquals(EnrollmentState.Finished(Outcome.REJECTED, "Anna"), c.state.value)
        assertEquals(StoredCredentials(), store.load())

        c.startAgain()
        assertEquals(EnrollmentState.EnterName("Anna"), c.state.value)
    }

    @Test
    fun spentPollingTokenEndsAsExpired() = runTest {
        api.createAnswers += { challenge() }
        api.statusAnswers += { throw ApiException(401, "unauthorized") }
        val c = controller()
        enterAndSubmit(c)

        advanceTimeBy(3_001)

        assertEquals(EnrollmentState.Finished(Outcome.EXPIRED, "Anna"), c.state.value)
        assertNull(sessions.session.value)
    }

    @Test
    fun cancelTellsTheServerAndStopsPolling() = runTest {
        api.createAnswers += { challenge() }
        val c = controller()
        enterAndSubmit(c)

        c.cancel()
        runCurrent()
        advanceTimeBy(10_000)

        assertEquals(listOf(challenge().requestId), api.cancelled)
        assertEquals(EnrollmentState.Finished(Outcome.CANCELLED, "Anna"), c.state.value)
        assertEquals(0, api.statusCalls)
        assertEquals(StoredCredentials(), store.load())
    }

    @Test
    fun restartResumesWaitingForAStoredRequest() = runTest {
        val pending = PendingEnrollment(UUID(0, 10), "1111-2222-3333", "poll-1", T0.plusSeconds(300), "Anna")
        store.save(StoredCredentials(pending = pending))
        api.statusAnswers += { status(EnrollmentStatus.APPROVED, withSession = true) }

        val c = controller()
        assertEquals(EnrollmentState.Waiting("1111-2222-3333", T0.plusSeconds(300)), c.state.value)
        runCurrent()

        assertEquals(EnrollmentState.Approved, c.state.value)
    }
}
