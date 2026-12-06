package ru.miveralta.assistant

import android.app.Application
import android.os.Build
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import ru.miveralta.assistant.api.RetrofitAuthApi
import ru.miveralta.assistant.api.model.DeviceInfo
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.enrollment.EnrollmentController
import ru.miveralta.assistant.enrollment.EnrollmentState
import ru.miveralta.assistant.session.KeystoreSessionStore
import ru.miveralta.assistant.session.SessionManager

class AppViewModel(application: Application) : AndroidViewModel(application) {
    private val store = KeystoreSessionStore(application)
    private val api = RetrofitAuthApi(BuildConfig.API_BASE_URL)
    private val sessions = SessionManager(api, store)
    private var controller: EnrollmentController? = null

    /** Null means the device is not enrolled; the UI shows enrollment. */
    val session: StateFlow<DeviceSession?> = sessions.session

    init {
        if (session.value != null) {
            // Confirms the stored session is still valid; a revoked one ends here and the
            // screen falls back to enrollment. Offline keeps the cached session.
            viewModelScope.launch { runCatching { sessions.authorized { api.me(it) } } }
        }
    }

    /** The current enrollment flow; a fresh one after the previous flow ended in a session. */
    fun enrollment(): EnrollmentController {
        controller?.takeIf { it.state.value != EnrollmentState.Approved }?.let { return it }
        return EnrollmentController(api, store, sessions, deviceInfo(), viewModelScope)
            .also { controller = it }
    }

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
