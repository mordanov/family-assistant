@file:UseSerializers(InstantSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.time.Instant
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
enum class ShoppingStatus {
    @SerialName("active") ACTIVE,
    @SerialName("purchased") PURCHASED,
    @SerialName("removed") REMOVED,
}

@Serializable
enum class UnitConflictChoice {
    @SerialName("use_existing_unit") USE_EXISTING_UNIT,
    @SerialName("keep_separate") KEEP_SEPARATE,
}

@Serializable
data class ShoppingItem(
    val id: UUID,
    val name: String,
    val quantity: String,
    val unit: String? = null,
    val category: String? = null,
    val status: ShoppingStatus,
    val visibility: Visibility = Visibility.FAMILY,
    val sourceCapture: RecordRef? = null,
    val addedBy: UUID,
    val createdAt: Instant,
    val updatedAt: Instant,
)

@Serializable
data class ShoppingList(
    val id: UUID,
    val name: String,
    val items: List<ShoppingItem>,
    val nextCursor: String? = null,
)

@Serializable
data class ShoppingItemCreate(
    val name: String,
    val quantity: String = "1",
    val unit: String? = null,
    val category: String? = null,
    val sourceCaptureId: UUID? = null,
    val unitConflictChoice: UnitConflictChoice? = null,
    val existingItemId: UUID? = null,
)

@Serializable
data class ShoppingItemPatch(
    val name: String? = null,
    val quantity: String? = null,
    val unit: String? = null,
    val category: String? = null,
)
