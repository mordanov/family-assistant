package ru.miveralta.assistant.session

import java.time.Duration
import java.time.Instant
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import ru.miveralta.assistant.api.ApiException
import ru.miveralta.assistant.api.AuthApi
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.api.model.ErrorCodes

/** The device can no longer act for its member and must enroll again. */
class SessionEndedException : Exception("Session ended")

/**
 * Owns the device session: attaches the access token, refreshes it once when it expires, and
 * ends the session when the backend revokes it or rejects the refresh token.
 */
class SessionManager(
    private val api: AuthApi,
    private val store: SessionStore,
    private val now: () -> Instant = Instant::now,
) {
    private val mutex = Mutex()
    private val _session = MutableStateFlow(store.load().session)

    /** The current session, or null when the device must enroll. */
    val session: StateFlow<DeviceSession?> = _session.asStateFlow()

    fun start(session: DeviceSession) {
        store.save(StoredCredentials(session = session))
        _session.value = session
    }

    /**
     * Runs [block] with a valid access token. Network failures propagate unchanged so callers can
     * show an offline state without losing the session.
     */
    suspend fun <T> authorized(block: suspend (accessToken: String) -> T): T {
        val current = _session.value ?: throw SessionEndedException()
        val token = if (current.accessExpiresAt <= now().plus(EXPIRY_MARGIN)) {
            refresh(current.accessToken)
        } else {
            current.accessToken
        }
        return try {
            block(token)
        } catch (e: ApiException) {
            when {
                e.status != 401 -> throw e
                e.code == ErrorCodes.UNAUTHORIZED -> retryAfterRefresh(token, block)
                else -> end()
            }
        }
    }

    /** Revokes this device on the server when reachable; the local session ends either way. */
    suspend fun logout() {
        val current = _session.value ?: return
        runCatching { api.logout(current.accessToken) }
        clear()
    }

    private suspend fun <T> retryAfterRefresh(staleToken: String, block: suspend (String) -> T): T {
        val fresh = refresh(staleToken)
        return try {
            block(fresh)
        } catch (e: ApiException) {
            if (e.status == 401) end() else throw e
        }
    }

    /** Refreshes once even when several calls notice the expiry together. */
    private suspend fun refresh(staleToken: String): String = mutex.withLock {
        val current = _session.value ?: throw SessionEndedException()
        if (current.accessToken != staleToken) return current.accessToken
        val renewed = try {
            api.refresh(current.refreshToken)
        } catch (e: ApiException) {
            if (e.status == 401) end() else throw e
        }
        start(renewed)
        renewed.accessToken
    }

    private fun end(): Nothing {
        clear()
        throw SessionEndedException()
    }

    private fun clear() {
        store.save(StoredCredentials())
        _session.value = null
    }

    private companion object {
        val EXPIRY_MARGIN: Duration = Duration.ofSeconds(30)
    }
}
