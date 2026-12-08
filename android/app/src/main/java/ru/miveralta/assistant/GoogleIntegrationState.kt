package ru.miveralta.assistant

import java.time.OffsetDateTime
import java.util.UUID
import ru.miveralta.assistant.api.model.GoogleCalendar
import ru.miveralta.assistant.api.model.GoogleCalendarAction
import ru.miveralta.assistant.api.model.GoogleCalendarEvent
import ru.miveralta.assistant.api.model.GoogleConnection
import ru.miveralta.assistant.api.model.GoogleConnectionStatus
import ru.miveralta.assistant.api.model.GoogleIntegrationStatus
import ru.miveralta.assistant.api.model.GoogleProviderStatus

internal enum class GoogleIntegrationError {
    NETWORK,
    RATE_LIMITED,
    AUTHORIZATION_FAILED,
    CALLBACK_INVALID,
    SESSION_REQUIRED,
    SERVER,
}

internal enum class GoogleIntegrationNotice { CONNECTED }

internal data class GoogleCalendarEntry(
    val connectionId: UUID,
    val calendar: GoogleCalendar,
)

internal data class GoogleOAuthNavigationEvent(val owner: UUID?, val sequence: Long = 0)

internal data class GoogleIntegrationUiState(
    val owner: UUID? = null,
    val status: GoogleIntegrationStatus? = null,
    val calendars: List<GoogleCalendarEntry> = emptyList(),
    val loading: Boolean = false,
    val startingAuthorization: Boolean = false,
    val busyConnectionIds: Set<UUID> = emptySet(),
    val busyCalendarIds: Set<UUID> = emptySet(),
    val error: GoogleIntegrationError? = null,
    val notice: GoogleIntegrationNotice? = null,
)

internal data class GoogleCalendarActionsUiState(
    val owner: UUID? = null,
    val calendarId: UUID? = null,
    val timeMin: OffsetDateTime? = null,
    val timeMax: OffsetDateTime? = null,
    val query: String? = null,
    val events: List<GoogleCalendarEvent> = emptyList(),
    val loadingEvents: Boolean = false,
    val savingAction: Boolean = false,
    val action: GoogleCalendarAction? = null,
    val error: GoogleIntegrationError? = null,
)

internal data class GoogleCalendarRefreshFailureState(
    val status: GoogleIntegrationStatus,
    val calendars: List<GoogleCalendarEntry>,
)

internal fun reconcileGoogleCalendarRefreshFailure(
    status: GoogleIntegrationStatus,
    connectionId: UUID,
    calendars: List<GoogleCalendarEntry>,
    refreshedStatus: GoogleIntegrationStatus?,
): GoogleCalendarRefreshFailureState {
    val connections = status.connections.map {
        if (it.id == connectionId) it.copy(status = GoogleConnectionStatus.ERROR) else it
    }
    val nextStatus = refreshedStatus ?: status.copy(
        status = googleProviderStatusAfterConnectionError(connections),
        connections = connections,
    )
    val connectedIds = nextStatus.connections
        .filter { it.status == GoogleConnectionStatus.CONNECTED }
        .mapTo(mutableSetOf()) { it.id }
    return GoogleCalendarRefreshFailureState(
        status = nextStatus,
        calendars = calendars.filter { it.connectionId in connectedIds },
    )
}

private fun googleProviderStatusAfterConnectionError(connections: List<GoogleConnection>) = when {
    connections.any { it.status == GoogleConnectionStatus.CONNECTED } -> GoogleProviderStatus.CONNECTED
    connections.any { it.status == GoogleConnectionStatus.NEEDS_REAUTH } -> GoogleProviderStatus.NEEDS_REAUTH
    else -> GoogleProviderStatus.ERROR
}
