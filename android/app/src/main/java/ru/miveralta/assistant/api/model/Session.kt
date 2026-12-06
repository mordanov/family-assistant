@file:UseSerializers(InstantSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.time.Instant
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
data class DeviceInfo(
    val name: String,
    val platform: String,
    val osVersion: String? = null,
    val appVersion: String,
)

@Serializable
data class EnrollmentCreateRequest(val displayName: String, val device: DeviceInfo)

@Serializable
data class EnrollmentChallenge(
    val requestId: UUID,
    /** Display only. Never use as a credential. */
    val code: String,
    /** Keep in app-private storage; authorizes status/cancel of this request only. */
    val pollingToken: String,
    val expiresAt: Instant,
    val pollIntervalSeconds: Int,
)

@Serializable
enum class EnrollmentStatus {
    @SerialName("pending") PENDING,
    @SerialName("approved") APPROVED,
    @SerialName("rejected") REJECTED,
    @SerialName("expired") EXPIRED,
    @SerialName("cancelled") CANCELLED,
}

@Serializable
data class EnrollmentStatusResponse(
    val status: EnrollmentStatus,
    val expiresAt: Instant,
    val pollIntervalSeconds: Int? = null,
    /** Delivered exactly once, with [EnrollmentStatus.APPROVED]. */
    val session: DeviceSession? = null,
)

@Serializable
data class UserSummary(val id: UUID, val displayName: String)

@Serializable
data class FamilySummary(val id: UUID, val name: String, val timezone: String)

@Serializable
data class DeviceSummary(val id: UUID, val name: String)

@Serializable
data class Me(val user: UserSummary, val family: FamilySummary, val device: DeviceSummary)

@Serializable
data class DeviceSession(
    val tokenType: String,
    val accessToken: String,
    val accessExpiresAt: Instant,
    val refreshToken: String,
    val refreshExpiresAt: Instant,
    val me: Me,
)

@Serializable
data class RefreshRequest(val refreshToken: String)

@Serializable
data class FamilyMember(val id: UUID, val displayName: String)

@Serializable
data class QuietHours(val start: String, val end: String)

@Serializable
data class FamilySettings(
    val timezone: String,
    val defaultVisibility: Visibility,
    val quietHours: QuietHours? = null,
)
