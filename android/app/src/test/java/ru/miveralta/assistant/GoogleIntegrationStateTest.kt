package ru.miveralta.assistant

import java.time.Instant
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Test
import ru.miveralta.assistant.api.model.GoogleCalendar
import ru.miveralta.assistant.api.model.GoogleConnection
import ru.miveralta.assistant.api.model.GoogleConnectionStatus
import ru.miveralta.assistant.api.model.GoogleIntegrationStatus
import ru.miveralta.assistant.api.model.GoogleProviderStatus

class GoogleIntegrationStateTest {
    private val connectedId = UUID.fromString("0193a1b2-0000-7000-8000-000000000081")
    private val otherId = UUID.fromString("0193a1b2-0000-7000-8000-000000000082")
    private val connectedCalendarId = UUID.fromString("0193a1b2-0000-7000-8000-000000000083")
    private val otherCalendarId = UUID.fromString("0193a1b2-0000-7000-8000-000000000084")

    @Test
    fun refreshedNonConnectedStatusesClearCachedCalendars() {
        val initialStatus = status(
            connection(connectedId, GoogleConnectionStatus.CONNECTED),
            connection(otherId, GoogleConnectionStatus.CONNECTED),
        )
        val refreshedStatus = status(
            connection(connectedId, GoogleConnectionStatus.REVOCATION_PENDING),
            connection(otherId, GoogleConnectionStatus.NEEDS_REAUTH),
        )

        val result = reconcileGoogleCalendarRefreshFailure(
            status = initialStatus,
            connectionId = connectedId,
            calendars = listOf(
                calendar(connectedId, connectedCalendarId),
                calendar(otherId, otherCalendarId),
            ),
            refreshedStatus = refreshedStatus,
        )

        assertEquals(refreshedStatus, result.status)
        assertEquals(emptyList<GoogleCalendarEntry>(), result.calendars)
    }

    @Test
    fun failedStatusRefreshMarksOnlyThatConnectionErrorAndClearsItsCalendars() {
        val initialStatus = status(
            connection(connectedId, GoogleConnectionStatus.CONNECTED),
            connection(otherId, GoogleConnectionStatus.CONNECTED),
        )

        val result = reconcileGoogleCalendarRefreshFailure(
            status = initialStatus,
            connectionId = connectedId,
            calendars = listOf(
                calendar(connectedId, connectedCalendarId),
                calendar(otherId, otherCalendarId),
            ),
            refreshedStatus = null,
        )

        assertEquals(GoogleProviderStatus.CONNECTED, result.status.status)
        assertEquals(GoogleConnectionStatus.ERROR, result.status.connections.first { it.id == connectedId }.status)
        assertEquals(
            listOf(otherCalendarId),
            result.calendars.map { it.calendar.id },
        )
    }

    @Test
    fun failedStatusRefreshDoesNotLeaveOnlyConnectionGloballyConnected() {
        val initialStatus = status(connection(connectedId, GoogleConnectionStatus.CONNECTED))

        val result = reconcileGoogleCalendarRefreshFailure(
            status = initialStatus,
            connectionId = connectedId,
            calendars = listOf(calendar(connectedId, connectedCalendarId)),
            refreshedStatus = null,
        )

        assertEquals(GoogleProviderStatus.ERROR, result.status.status)
        assertEquals(GoogleConnectionStatus.ERROR, result.status.connections.single().status)
        assertEquals(emptyList<GoogleCalendarEntry>(), result.calendars)
    }

    private fun status(vararg connections: GoogleConnection) = GoogleIntegrationStatus(
        status = GoogleProviderStatus.CONNECTED,
        connections = connections.toList(),
    )

    private fun connection(id: UUID, status: GoogleConnectionStatus) = GoogleConnection(
        id = id,
        email = "$id@example.test",
        status = status,
        connectedAt = Instant.parse("2026-12-08T10:00:00Z"),
    )

    private fun calendar(connectionId: UUID, calendarId: UUID) = GoogleCalendarEntry(
        connectionId = connectionId,
        calendar = GoogleCalendar(
            id = calendarId,
            summary = "Calendar",
            accessRole = "reader",
            sharingEnabled = true,
            actionsEnabled = true,
            canEnableActions = true,
        ),
    )
}
