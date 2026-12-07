@file:UseSerializers(InstantSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.time.Instant
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
enum class TaskStatus {
    @SerialName("open") OPEN,
    @SerialName("in_progress") IN_PROGRESS,
    @SerialName("completed") COMPLETED,
    @SerialName("cancelled") CANCELLED,
}

@Serializable
enum class TaskPriority {
    @SerialName("low") LOW,
    @SerialName("normal") NORMAL,
    @SerialName("high") HIGH,
}

@Serializable
data class Task(
    val id: UUID,
    val canEdit: Boolean,
    val canUpdateStatus: Boolean,
    val title: String,
    val description: String? = null,
    val dueDate: String? = null,
    val dueAt: Instant? = null,
    val dueTimezone: String? = null,
    val temporalPhrase: String? = null,
    val temporalResolutionVersion: String? = null,
    val priority: TaskPriority,
    val visibility: Visibility,
    val assigneeId: UUID? = null,
    val status: TaskStatus,
    val sourceCaptures: List<RecordRef>,
    val topics: List<String>,
    val ideas: List<RecordRef>,
    val trips: List<RecordRef>,
    val createdAt: Instant,
    val updatedAt: Instant,
)

@Serializable
data class TaskCreate(
    val title: String,
    val description: String? = null,
    val dueDate: String? = null,
    val dueAt: Instant? = null,
    val dueTimezone: String? = null,
    val temporalPhrase: String? = null,
    val temporalResolutionVersion: String? = null,
    val priority: TaskPriority = TaskPriority.NORMAL,
    val visibility: Visibility = Visibility.PRIVATE,
    val assigneeId: UUID? = null,
    val assignmentConfirmation: TaskAssignmentConfirmation? = null,
    val sourceCaptureIds: List<UUID> = emptyList(),
    val topics: List<String> = emptyList(),
    val ideaIds: List<UUID> = emptyList(),
    val tripIds: List<UUID> = emptyList(),
)

@Serializable
data class TaskPatch(
    val title: String? = null,
    val description: String? = null,
    val dueDate: String? = null,
    val dueAt: Instant? = null,
    val dueTimezone: String? = null,
    val temporalPhrase: String? = null,
    val temporalResolutionVersion: String? = null,
    val priority: TaskPriority? = null,
    val visibility: Visibility? = null,
    val assigneeId: UUID? = null,
    val assignmentConfirmation: TaskAssignmentConfirmation? = null,
    val sourceCaptureIds: List<UUID>? = null,
    val topics: List<String>? = null,
    val ideaIds: List<UUID>? = null,
    val tripIds: List<UUID>? = null,
    val status: TaskStatus? = null,
)

@Serializable
data class TaskAssignmentConfirmation(val taskTitle: String, val assigneeId: UUID)
