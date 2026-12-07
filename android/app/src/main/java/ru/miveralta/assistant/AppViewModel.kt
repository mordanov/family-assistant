package ru.miveralta.assistant

import android.app.Application
import android.content.Intent
import android.os.Build
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import java.util.UUID
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import ru.miveralta.assistant.api.model.DeviceInfo
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.enrollment.EnrollmentController
import ru.miveralta.assistant.enrollment.EnrollmentState

class AppViewModel(application: Application) : AndroidViewModel(application) {
    private val app = application as AssistantApplication
    private val store = app.store
    private val api = app.api
    private val sessions = app.sessions
    internal val captures = app.captures
    private var controller: EnrollmentController? = null
    internal val incomingShare = MutableStateFlow<IncomingShare?>(null)

    /** Null means the device is not enrolled; the UI shows enrollment. */
    val session: StateFlow<DeviceSession?> = sessions.session

    init {
        viewModelScope.launch {
            captures.startRecovery()
            session.collect { current ->
                if (incomingShare.value?.owner != current?.me?.device?.id) incomingShare.value = null
                if (current != null) captures.recover()
            }
        }
        if (session.value != null) {
            // Confirms the stored session is still valid; a revoked one ends here and the
            // screen falls back to enrollment. Offline keeps the cached session.
            viewModelScope.launch { runCatching { sessions.authorized { api.me(it) } } }
        }
    }

    internal fun receiveShare(intent: Intent): Boolean {
        val owner = session.value?.me?.device?.id ?: return false
        incomingShare.value = IncomingShare(owner, intent)
        return true
    }

    /** The current enrollment flow; a fresh one after the previous flow ended in a session. */
    fun enrollment(): EnrollmentController {
        controller?.takeIf { it.state.value != EnrollmentState.Approved }?.let { return it }
        return EnrollmentController(api, store, sessions, deviceInfo(), viewModelScope)
            .also { controller = it }
    }

    internal class IncomingShare(val owner: UUID, val intent: Intent)

    fun logout() {
        viewModelScope.launch { sessions.logout() }
    }

    private fun deviceInfo() = DeviceInfo(
        name = "${Build.MANUFACTURER} ${Build.MODEL}".trim().take(80).ifEmpty { "Android" },
        platform = "android",
        osVersion = "Android ${Build.VERSION.RELEASE}".take(32),
        appVersion = BuildConfig.VERSION_NAME.take(32),
    )
}
