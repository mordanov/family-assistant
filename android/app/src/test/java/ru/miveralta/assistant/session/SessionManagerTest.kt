package ru.miveralta.assistant.session

import java.io.IOException
import java.util.UUID
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.test.runTest
import kotlinx.coroutines.yield
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import ru.miveralta.assistant.api.ApiException
import ru.miveralta.assistant.api.AuthApi
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.testing.FakeAuthApi
import ru.miveralta.assistant.testing.T0
import ru.miveralta.assistant.testing.session

class SessionManagerTest {
    private val api = FakeAuthApi()
    private val store = InMemorySessionStore()

    private fun manager(initial: DeviceSession) =
        SessionManager(api, store.also { it.save(StoredCredentials(session = initial)) }, now = { T0 })

    private suspend fun failure(block: suspend () -> Unit): Throwable? =
        runCatching { block() }.exceptionOrNull()

    @Test
    fun expiredAccessTokenIsRefreshedOnceForConcurrentCalls() = runTest {
        val m = manager(session(accessExpiresAt = T0.minusSeconds(1)))
        api.refreshAnswers += {
            session(access = "access-2", refresh = "refresh-2")
        }

        val tokens = (1..3).map { async { m.authorized { token -> yield(); token } } }.awaitAll()

        assertEquals(listOf("access-2", "access-2", "access-2"), tokens)
        assertEquals(listOf("refresh-1"), api.refreshedWith)
        assertEquals("refresh-2", store.load().session?.refreshToken)
    }

    @Test
    fun unauthorizedAnswerRefreshesAndRetries() = runTest {
        val m = manager(session())
        api.refreshAnswers += { session(access = "access-2", refresh = "refresh-2") }
        val seen = mutableListOf<String>()

        val result = m.authorized { token ->
            seen += token
            if (token == "access-1") throw ApiException(401, "unauthorized")
            "ok"
        }

        assertEquals("ok", result)
        assertEquals(listOf("access-1", "access-2"), seen)
    }

    @Test
    fun revokedSessionEndsAndForgetsCredentials() = runTest {
        val m = manager(session())

        val error = failure { m.authorized { throw ApiException(401, "session_revoked") } }

        assertTrue(error is SessionEndedException)

        assertNull(m.session.value)
        assertEquals(StoredCredentials(), store.load())
    }

    @Test
    fun rejectedRefreshEndsTheSession() = runTest {
        val m = manager(session(accessExpiresAt = T0.minusSeconds(1)))
        api.refreshAnswers += { throw ApiException(401, "session_revoked") }

        assertTrue(failure { m.authorized { "unreachable" } } is SessionEndedException)
        assertNull(m.session.value)
    }

    @Test
    fun networkFailureKeepsTheSession() = runTest {
        val m = manager(session(accessExpiresAt = T0.minusSeconds(1)))
        api.refreshAnswers += { throw IOException("offline") }

        assertTrue(failure { m.authorized { "unreachable" } } is IOException)
        assertEquals(session(accessExpiresAt = T0.minusSeconds(1)), m.session.value)
    }

    @Test
    fun logoutRevokesOnServerAndClearsLocally() = runTest {
        val m = manager(session())

        m.logout()

        assertEquals(listOf("access-1"), api.loggedOut)
        assertNull(m.session.value)
        assertEquals(StoredCredentials(), store.load())
    }

    @Test
    fun staleCaptureRequestNeverRetriesWithTheNewEnrollment() = runTest {
        val original = session()
        val m = manager(original)
        val transmitted = CompletableDeferred<Unit>()
        val respond = CompletableDeferred<Unit>()
        val result = async {
            failure {
                m.authorized(original.me.device.id) { token ->
                    assertEquals(original.accessToken, token)
                    transmitted.complete(Unit)
                    respond.await()
                    throw ApiException(401, "unauthorized")
                }
            }
        }
        transmitted.await()
        val replacement = session(access = "new-account").let {
            it.copy(me = it.me.copy(device = it.me.device.copy(id = UUID.randomUUID())))
        }
        m.start(replacement)
        respond.complete(Unit)

        assertTrue(result.await() is SessionEndedException)
        assertEquals(replacement, m.session.value)
    }

    @Test
    fun logoutDuringRefreshRevokesUsingTheRotatedToken() = runTest {
        val started = CompletableDeferred<Unit>()
        val respond = CompletableDeferred<Unit>()
        val initial = session(accessExpiresAt = T0.minusSeconds(1))
        store.save(StoredCredentials(session = initial))
        val delayedApi = object : AuthApi by api {
            override suspend fun refresh(refreshToken: String): DeviceSession {
                started.complete(Unit)
                respond.await()
                return session(access = "rotated")
            }
        }
        val m = SessionManager(delayedApi, store, now = { T0 })

        val request = async { m.authorized { it } }
        started.await()
        val logout = async { m.logout() }
        yield()
        respond.complete(Unit)
        request.await()
        logout.await()

        assertEquals(listOf("rotated"), api.loggedOut)
        assertNull(m.session.value)
    }
}
