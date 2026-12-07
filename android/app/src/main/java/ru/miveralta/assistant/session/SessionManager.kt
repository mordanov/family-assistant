package ru.miveralta.assistant.session

import java.io.IOException
import java.time.Duration
import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.CancellationException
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

    @Synchronized
    fun start(session: DeviceSession) = replace(session)

    /**
     * Runs [block] with a valid access token. Network failures propagate unchanged so callers can
     * show an offline state without losing the session.
     */
    suspend fun <T> authorized(
        deviceId: UUID? = null,
        block: suspend (accessToken: String) -> T,
    ): T {
        val current = current(deviceId)
        val owner = current.me.device.id
        val credential = if (current.accessExpiresAt <= now().plus(EXPIRY_MARGIN)) {
            refresh(owner, current.accessToken)
        } else {
            current
        }
        return try {
            block(credential.accessToken)
        } catch (e: ApiException) {
            when {
                e.status != 401 -> throw e
                e.code == ErrorCodes.UNAUTHORIZED -> retryAfterRefresh(owner, credential.accessToken, block)
                else -> end(credential)
            }
        }
    }

    /** Revokes this device on the server when reachable; the local session ends either way. */
    suspend fun logout() {
        val owner = _session.value?.me?.device?.id ?: return
        val departing = mutex.withLock {
            val current = _session.value?.takeIf { it.me.device.id == owner } ?: return
            if (!replaceIfCurrent(current, null)) return
            current
        }
        try {
            api.logout(departing.accessToken)
        } catch (e: CancellationException) {
            throw e
        } catch (_: IOException) {
        } catch (_: ApiException) {
        }
    }

    private suspend fun <T> retryAfterRefresh(owner: UUID, staleToken: String, block: suspend (String) -> T): T {
        val fresh = refresh(owner, staleToken)
        return try {
            block(fresh.accessToken)
        } catch (e: ApiException) {
            if (e.status == 401) end(fresh) else throw e
        }
    }

    /** Refreshes once even when several calls notice the expiry together. */
    private suspend fun refresh(owner: UUID, staleToken: String): DeviceSession = mutex.withLock {
        val current = current(owner)
        if (current.accessToken != staleToken) return current
        val renewed = try {
            api.refresh(current.refreshToken)
        } catch (e: ApiException) {
            if (e.status == 401) end(current) else throw e
        }
        if (renewed.me.device.id != owner) end(current)
        if (!replaceIfCurrent(current, renewed)) throw SessionEndedException()
        renewed
    }

    private fun current(owner: UUID?): DeviceSession =
        _session.value?.takeIf { owner == null || owner == it.me.device.id } ?: throw SessionEndedException()

    private fun end(expected: DeviceSession): Nothing {
        replaceIfCurrent(expected, null)
        throw SessionEndedException()
    }

    @Synchronized
    private fun replaceIfCurrent(expected: DeviceSession, updated: DeviceSession?): Boolean {
        if (_session.value !== expected) return false
        replace(updated)
        return true
    }

    private fun replace(updated: DeviceSession?) {
        store.save(StoredCredentials(session = updated))
        _session.value = updated
    }

    private companion object {
        val EXPIRY_MARGIN: Duration = Duration.ofSeconds(30)
    }
}
