package ru.miveralta.assistant.probe

import android.app.Application
import android.content.Context
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import java.util.UUID
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import ru.miveralta.assistant.BuildConfig

data class ProbeUiState(
    val baseUrl: String,
    val token: String = "",
    val probeId: UUID,
    val sending: Boolean = false,
    val result: ProbeResult? = null,
)

class ProbeViewModel(application: Application) : AndroidViewModel(application) {
    private val prefs = application.getSharedPreferences("probe", Context.MODE_PRIVATE)

    private val _state = MutableStateFlow(
        ProbeUiState(
            baseUrl = prefs.getString(KEY_BASE_URL, null) ?: BuildConfig.API_BASE_URL,
            probeId = prefs.getString(KEY_PROBE_ID, null)?.let(UUID::fromString) ?: newProbeId(),
        ),
    )
    val state: StateFlow<ProbeUiState> = _state.asStateFlow()

    fun onBaseUrlChange(value: String) {
        prefs.edit().putString(KEY_BASE_URL, value).apply()
        _state.update { it.copy(baseUrl = value) }
    }

    // The credential stays in memory only; it is never persisted or built into the APK.
    fun onTokenChange(value: String) = _state.update { it.copy(token = value) }

    fun regenerateProbeId() = _state.update { it.copy(probeId = newProbeId(), result = null) }

    fun send() {
        val current = _state.value
        if (current.sending) return
        _state.update { it.copy(sending = true, result = null) }
        viewModelScope.launch {
            val result = runCatching { ProbeClient(current.baseUrl).send(current.token, current.probeId) }
                .getOrElse { ProbeResult.Failure(it.message ?: "Invalid server address", retryable = false) }
            _state.update { it.copy(sending = false, result = result) }
        }
    }

    private fun newProbeId(): UUID = UUID.randomUUID().also {
        prefs.edit().putString(KEY_PROBE_ID, it.toString()).apply()
    }

    private companion object {
        const val KEY_BASE_URL = "base_url"
        const val KEY_PROBE_ID = "probe_id"
    }
}
