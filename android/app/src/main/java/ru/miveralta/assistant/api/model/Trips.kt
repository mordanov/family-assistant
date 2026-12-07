@file:UseSerializers(InstantSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.time.Instant
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
enum class PreparationStatus {
    @SerialName("needed") NEEDED,
    @SerialName("packed") PACKED,
}

@Serializable
data class PreparationItemCreate(val name: String)

@Serializable
data class PreparationItemPatch(val status: PreparationStatus)

@Serializable
data class PreparationItem(val id: UUID, val name: String, val status: PreparationStatus)

@Serializable
data class Trip(
    val id: UUID,
    val destination: String,
    val startDate: String? = null,
    val endDate: String? = null,
    val visibility: Visibility,
    val participants: List<FamilyMember>,
    val preparationItems: List<PreparationItem>,
    val ideas: List<RecordRef>,
    val tasks: List<RecordRef>,
    val sourceCaptures: List<RecordRef>,
    val createdAt: Instant,
    val updatedAt: Instant,
)

@Serializable
data class TripCreate(
    val destination: String,
    val startDate: String? = null,
    val endDate: String? = null,
    val visibility: Visibility = Visibility.FAMILY,
    val participantIds: List<UUID> = emptyList(),
    val preparationItems: List<PreparationItemCreate> = emptyList(),
    val ideaIds: List<UUID> = emptyList(),
    val taskIds: List<UUID> = emptyList(),
    val sourceCaptureIds: List<UUID> = emptyList(),
)

@Serializable
data class TripPatch(
    val destination: String? = null,
    val startDate: String? = null,
    val endDate: String? = null,
    val visibility: Visibility? = null,
    val participantIds: List<UUID>? = null,
    val preparationItems: List<PreparationItemCreate>? = null,
    val ideaIds: List<UUID>? = null,
    val taskIds: List<UUID>? = null,
    val sourceCaptureIds: List<UUID>? = null,
)

@Serializable
data class TripDateChange(
    val id: UUID,
    val oldStartDate: String? = null,
    val oldEndDate: String? = null,
    val newStartDate: String? = null,
    val newEndDate: String? = null,
    val changedBy: UUID,
    val changedAt: Instant,
)
