package ru.miveralta.assistant.testing

import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.yield
import ru.miveralta.assistant.api.AuthApi
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.api.model.DeviceSummary
import ru.miveralta.assistant.api.model.EnrollmentChallenge
import ru.miveralta.assistant.api.model.EnrollmentCreateRequest
import ru.miveralta.assistant.api.model.EnrollmentStatusResponse
import ru.miveralta.assistant.api.model.FamilySummary
import ru.miveralta.assistant.api.model.Me
import ru.miveralta.assistant.api.model.UserSummary

val T0: Instant = Instant.parse("2025-01-01T10:00:00Z")

fun session(
    access: String = "access-1",
    refresh: String = "refresh-1",
    accessExpiresAt: Instant = T0.plusSeconds(900),
) = DeviceSession(
    tokenType = "Bearer",
    accessToken = access,
    accessExpiresAt = accessExpiresAt,
    refreshToken = refresh,
    refreshExpiresAt = T0.plusSeconds(90L * 86400),
    me = Me(
        user = UserSummary(UUID(0, 1), "Anna"),
        family = FamilySummary(UUID(0, 2), "Miveralta", "Europe/Madrid"),
        device = DeviceSummary(UUID(0, 3), "Pixel"),
    ),
)

fun challenge(code: String = "1234-5678-9012", interval: Int = 3) = EnrollmentChallenge(
    requestId = UUID(0, 10),
    code = code,
    pollingToken = "poll-1",
    expiresAt = T0.plusSeconds(600),
    pollIntervalSeconds = interval,
)

/** Scripted [AuthApi]: each call takes the next answer from its queue (a value or a thrown error). */
class FakeAuthApi : AuthApi {
    val createAnswers = ArrayDeque<() -> EnrollmentChallenge>()
    val statusAnswers = ArrayDeque<() -> EnrollmentStatusResponse>()
    val refreshAnswers = ArrayDeque<() -> DeviceSession>()

    val createKeys = mutableListOf<UUID>()
    val createBodies = mutableListOf<EnrollmentCreateRequest>()
    var statusCalls = 0
    val cancelled = mutableListOf<UUID>()
    val refreshedWith = mutableListOf<String>()
    val loggedOut = mutableListOf<String>()

    override suspend fun createEnrollment(idempotencyKey: UUID, body: EnrollmentCreateRequest): EnrollmentChallenge {
        createKeys += idempotencyKey
        createBodies += body
        return createAnswers.removeFirst()()
    }

    override suspend fun enrollmentStatus(requestId: UUID, pollingToken: String): EnrollmentStatusResponse {
        statusCalls++
        return statusAnswers.removeFirst()()
    }

    override suspend fun cancelEnrollment(requestId: UUID, pollingToken: String) {
        cancelled += requestId
    }

    override suspend fun refresh(refreshToken: String): DeviceSession {
        refreshedWith += refreshToken
        yield() // Lets concurrent callers reach the refresh while this one is in flight.
        return refreshAnswers.removeFirst()()
    }

    override suspend fun logout(accessToken: String) {
        loggedOut += accessToken
    }

    override suspend fun me(accessToken: String): Me = session().me
}
