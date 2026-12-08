@file:UseSerializers(OffsetDateTimeSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.time.OffsetDateTime
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
enum class PrivacyOperation {
    @SerialName("export") EXPORT,
    @SerialName("delete") DELETE,
}

@Serializable
enum class PrivacyScope {
    @SerialName("user") USER,
    @SerialName("family") FAMILY,
}

@Serializable
enum class PrivacyRequestStatus {
    @SerialName("awaiting_confirmation") AWAITING_CONFIRMATION,
    @SerialName("pending") PENDING,
    @SerialName("processing") PROCESSING,
    @SerialName("completed") COMPLETED,
    @SerialName("expired") EXPIRED,
    @SerialName("failed") FAILED,
}

@Serializable
enum class PartnerDataProvider {
    @SerialName("kitchen") KITCHEN,
    @SerialName("movies") MOVIES,
    @SerialName("google_calendar") GOOGLE_CALENDAR,
}

@Serializable
data class PrivacyRequestCreate(
    val operation: PrivacyOperation,
    val scope: PrivacyScope = PrivacyScope.USER,
)

@Serializable
data class PrivacyRequestConfirm(val actionDigest: String)

@Serializable
data class PrivacyRequestView(
    val id: UUID,
    val operation: PrivacyOperation,
    val scope: PrivacyScope,
    val status: PrivacyRequestStatus,
    val actionDigest: String?,
    val failureCode: String?,
    val partnerDataRemaining: List<PartnerDataProvider>,
    val createdAt: OffsetDateTime,
    val completedAt: OffsetDateTime?,
)

@Serializable
data class PrivacyUsage(
    val userBytes: Long,
    val userBudgetBytes: Long,
    val familyBytes: Long,
    val familyBudgetBytes: Long,
)
