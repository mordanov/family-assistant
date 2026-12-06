package ru.miveralta.assistant.enrollment

import java.io.IOException
import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import ru.miveralta.assistant.api.ApiException
import ru.miveralta.assistant.api.AuthApi
import ru.miveralta.assistant.api.model.DeviceInfo
import ru.miveralta.assistant.api.model.EnrollmentCreateRequest
import ru.miveralta.assistant.api.model.EnrollmentStatus
import ru.miveralta.assistant.api.model.ErrorCodes
import ru.miveralta.assistant.session.PendingEnrollment
import ru.miveralta.assistant.session.SessionManager
import ru.miveralta.assistant.session.SessionStore
import ru.miveralta.assistant.session.StoredCredentials

enum class SubmitError { NETWORK, RATE_LIMITED, SERVER }

enum class Outcome { REJECTED, EXPIRED, CANCELLED }

sealed interface EnrollmentState {
    data class EnterName(
        val name: String = "",
        val submitting: Boolean = false,
        val error: SubmitError? = null,
    ) : EnrollmentState

    /** The code is on screen and the app is waiting for the administrator. */
    data class Waiting(
        val code: String,
        val expiresAt: Instant,
        val offline: Boolean = false,
        val cancelling: Boolean = false,
    ) : EnrollmentState

    data class Finished(val outcome: Outcome, val name: String) : EnrollmentState

    /** The session is stored in [SessionManager]; the app opens the assistant. */
    data object Approved : EnrollmentState
}

/**
 * Enrollment from the member's side (spec §12.3). Shows no family data: the only server data it
 * displays is the code of its own request.
 */
class EnrollmentController(
    private val api: AuthApi,
    private val store: SessionStore,
    private val sessions: SessionManager,
    private val device: DeviceInfo,
    private val scope: CoroutineScope,
    private val now: () -> Instant = Instant::now,
    private val newKey: () -> UUID = UUID::randomUUID,
) {
    private val _state = MutableStateFlow<EnrollmentState>(EnrollmentState.EnterName())
    val state: StateFlow<EnrollmentState> = _state.asStateFlow()

    private var pollJob: Job? = null

    /** Kept across retries of one submission so a lost response replays instead of duplicating. */
    private var attemptKey: UUID? = null

    init {
        store.load().pending?.let { poll(it, initialDelaySeconds = 0, intervalSeconds = DEFAULT_INTERVAL) }
    }

    fun onNameChange(name: String) {
        val current = _state.value as? EnrollmentState.EnterName ?: return
        if (current.submitting) return
        attemptKey = null
        _state.value = current.copy(name = name.take(MAX_NAME), error = null)
    }

    fun submit() {
        val current = _state.value as? EnrollmentState.EnterName ?: return
        val name = current.name.trim()
        if (current.submitting || name.isEmpty()) return
        val key = attemptKey ?: newKey().also { attemptKey = it }
        _state.value = current.copy(submitting = true, error = null)
        scope.launch {
            try {
                val challenge = api.createEnrollment(key, EnrollmentCreateRequest(name, device))
                attemptKey = null
                val pending = PendingEnrollment(
                    requestId = challenge.requestId,
                    code = challenge.code,
                    pollingToken = challenge.pollingToken,
                    expiresAt = challenge.expiresAt,
                    displayName = name,
                )
                store.save(StoredCredentials(pending = pending))
                poll(pending, challenge.pollIntervalSeconds, challenge.pollIntervalSeconds)
            } catch (e: IOException) {
                _state.value = EnrollmentState.EnterName(current.name, error = SubmitError.NETWORK)
            } catch (e: ApiException) {
                if (e.status < 500) attemptKey = null
                val error = if (e.code == ErrorCodes.RATE_LIMITED) SubmitError.RATE_LIMITED else SubmitError.SERVER
                _state.value = EnrollmentState.EnterName(current.name, error = error)
            }
        }
    }

    /** Checks again immediately instead of waiting for the next backoff step. */
    fun retryNow() {
        if ((_state.value as? EnrollmentState.Waiting)?.cancelling != false) return
        store.load().pending?.let { poll(it, initialDelaySeconds = 0, intervalSeconds = DEFAULT_INTERVAL) }
    }

    fun cancel() {
        val current = _state.value as? EnrollmentState.Waiting ?: return
        if (current.cancelling) return
        val pending = store.load().pending ?: return
        pollJob?.cancel()
        _state.value = current.copy(cancelling = true)
        scope.launch {
            // Best effort: an unreachable server lets the request expire on its own.
            runCatching { api.cancelEnrollment(pending.requestId, pending.pollingToken) }
            finish(Outcome.CANCELLED, pending.displayName)
        }
    }

    fun startAgain() {
        val current = _state.value as? EnrollmentState.Finished ?: return
        _state.value = EnrollmentState.EnterName(current.name)
    }

    private fun poll(pending: PendingEnrollment, initialDelaySeconds: Int, intervalSeconds: Int) {
        pollJob?.cancel()
        _state.value = EnrollmentState.Waiting(pending.code, pending.expiresAt)
        pollJob = scope.launch {
            var waitSeconds = initialDelaySeconds.toLong()
            var interval = intervalSeconds.toLong()
            while (true) {
                delay(waitSeconds * 1000)
                try {
                    val status = api.enrollmentStatus(pending.requestId, pending.pollingToken)
                    when (status.status) {
                        EnrollmentStatus.PENDING -> {
                            interval = status.pollIntervalSeconds?.toLong() ?: interval
                            waitSeconds = interval
                            setOffline(false)
                        }
                        EnrollmentStatus.APPROVED -> {
                            val session = status.session
                            if (session == null) {
                                finish(Outcome.EXPIRED, pending.displayName)
                            } else {
                                sessions.start(session)
                                _state.value = EnrollmentState.Approved
                            }
                            return@launch
                        }
                        EnrollmentStatus.REJECTED -> return@launch finish(Outcome.REJECTED, pending.displayName)
                        EnrollmentStatus.EXPIRED -> return@launch finish(Outcome.EXPIRED, pending.displayName)
                        EnrollmentStatus.CANCELLED -> return@launch finish(Outcome.CANCELLED, pending.displayName)
                    }
                } catch (e: IOException) {
                    if (now() >= pending.expiresAt) return@launch finish(Outcome.EXPIRED, pending.displayName)
                    setOffline(true)
                    waitSeconds = backoff(waitSeconds, interval)
                } catch (e: ApiException) {
                    // The polling token is spent or unknown: this request can no longer succeed.
                    if (e.status == 401 || e.status == 404) {
                        return@launch finish(Outcome.EXPIRED, pending.displayName)
                    }
                    if (now() >= pending.expiresAt) return@launch finish(Outcome.EXPIRED, pending.displayName)
                    setOffline(e.status >= 500)
                    waitSeconds = e.retryAfterSeconds ?: backoff(waitSeconds, interval)
                }
            }
        }
    }

    private fun setOffline(offline: Boolean) {
        val current = _state.value as? EnrollmentState.Waiting ?: return
        if (current.offline != offline) _state.value = current.copy(offline = offline)
    }

    private fun finish(outcome: Outcome, name: String) {
        store.save(StoredCredentials())
        _state.value = EnrollmentState.Finished(outcome, name)
    }

    private fun backoff(previous: Long, interval: Long) =
        (maxOf(previous, interval) * 2).coerceAtMost(MAX_BACKOFF_SECONDS)

    private companion object {
        const val DEFAULT_INTERVAL = 3
        const val MAX_BACKOFF_SECONDS = 60L
        const val MAX_NAME = 60
    }
}
