@file:UseSerializers(InstantSerializer::class, OffsetDateTimeSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.time.Instant
import java.time.OffsetDateTime
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
enum class GoogleProviderStatus {
    @SerialName("not_configured") NOT_CONFIGURED,
    @SerialName("disconnected") DISCONNECTED,
    @SerialName("connected") CONNECTED,
    @SerialName("needs_reauth") NEEDS_REAUTH,
    @SerialName("error") ERROR,
}

@Serializable
enum class GoogleConnectionStatus {
    @SerialName("connected") CONNECTED,
    @SerialName("needs_reauth") NEEDS_REAUTH,
    @SerialName("disconnected") DISCONNECTED,
    @SerialName("error") ERROR,
    @SerialName("revocation_pending") REVOCATION_PENDING,
}

@Serializable
data class GoogleConnection(
    val id: UUID,
    val email: String,
    val status: GoogleConnectionStatus,
    val connectedAt: Instant,
)

@Serializable
data class GoogleCalendar(
    val id: UUID,
    val summary: String,
    val timezone: String? = null,
    val accessRole: String,
    val sharingEnabled: Boolean,
    val actionsEnabled: Boolean,
    val canEnableActions: Boolean,
)

@Serializable
data class GoogleConnectionDetail(
    val id: UUID,
    val email: String,
    val status: GoogleConnectionStatus,
    val connectedAt: Instant,
    val calendars: List<GoogleCalendar>,
)

@Serializable
data class GoogleIntegrationStatus(
    val status: GoogleProviderStatus,
    val connections: List<GoogleConnection> = emptyList(),
)

@Serializable
data class GoogleConnectResponse(
    val authorizationUrl: String,
    val expiresAt: Instant,
)

@Serializable
data class GoogleCallbackRedemption(val code: String)

@Serializable
data class GoogleCalendarPermissions(
    val sharingEnabled: Boolean,
    val actionsEnabled: Boolean,
)

@Serializable
data class GoogleCalendarEvent(
    val eventId: String,
    val summary: String,
    val startAt: OffsetDateTime,
    val endAt: OffsetDateTime,
    val timezone: String,
    val etag: String,
    val recurringEventId: String? = null,
    val allDay: Boolean = false,
)

@Serializable
enum class GoogleCalendarActionOperation {
    @SerialName("create") CREATE,
    @SerialName("reschedule") RESCHEDULE,
    @SerialName("cancel") CANCEL,
}

@Serializable
enum class GoogleCalendarActionScope {
    @SerialName("occurrence") OCCURRENCE,
    @SerialName("series") SERIES,
}

@Serializable
enum class GoogleCalendarActionStatus {
    @SerialName("pending") PENDING,
    @SerialName("succeeded") SUCCEEDED,
    @SerialName("cancelled") CANCELLED,
    @SerialName("expired") EXPIRED,
    @SerialName("failed") FAILED,
    @SerialName("stale") STALE,
    @SerialName("outcome_unknown") OUTCOME_UNKNOWN,
}

@Serializable
data class GoogleCalendarActionCreate(
    val calendarId: UUID,
    val operation: GoogleCalendarActionOperation,
    val eventId: String? = null,
    val expectedEtag: String? = null,
    val scope: GoogleCalendarActionScope = GoogleCalendarActionScope.OCCURRENCE,
    val summary: String? = null,
    val startAt: OffsetDateTime? = null,
    val endAt: OffsetDateTime? = null,
    val timezone: String? = null,
)

@Serializable
data class GoogleCalendarActionResolve(val actionDigest: String)

@Serializable
data class GoogleCalendarAction(
    val id: UUID,
    val operation: GoogleCalendarActionOperation,
    val status: GoogleCalendarActionStatus,
    val actionDigest: String,
    val expiresAt: Instant,
    val calendar: GoogleCalendar,
    val scope: GoogleCalendarActionScope,
    val beforeEvent: GoogleCalendarEvent? = null,
    val proposedSummary: String? = null,
    val proposedStartAt: OffsetDateTime? = null,
    val proposedEndAt: OffsetDateTime? = null,
    val proposedTimezone: String? = null,
    val conflicts: List<GoogleCalendarEvent> = emptyList(),
    val resultEvent: GoogleCalendarEvent? = null,
    val failureCode: String? = null,
)
