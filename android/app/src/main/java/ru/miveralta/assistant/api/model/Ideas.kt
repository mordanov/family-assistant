@file:UseSerializers(InstantSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.time.Instant
import java.util.UUID
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
data class Idea(
    val id: UUID,
    val title: String,
    val description: String? = null,
    val visibility: Visibility,
    val tags: List<String>,
    val sourceCaptures: List<RecordRef>,
    val trips: List<RecordRef>,
    val tasks: List<RecordRef>,
    val createdAt: Instant,
    val updatedAt: Instant,
)

@Serializable
data class IdeaCreate(
    val title: String,
    val description: String? = null,
    val visibility: Visibility = Visibility.FAMILY,
    val tags: List<String> = emptyList(),
    val sourceCaptureIds: List<UUID> = emptyList(),
    val tripIds: List<UUID> = emptyList(),
    val taskIds: List<UUID> = emptyList(),
)

@Serializable
data class IdeaPatch(
    val title: String? = null,
    val description: String? = null,
    val visibility: Visibility? = null,
    val tags: List<String>? = null,
    val sourceCaptureIds: List<UUID>? = null,
    val tripIds: List<UUID>? = null,
    val taskIds: List<UUID>? = null,
)
