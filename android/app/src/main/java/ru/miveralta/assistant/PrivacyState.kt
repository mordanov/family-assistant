@file:UseSerializers(UuidSerializer::class)

package ru.miveralta.assistant

import java.util.UUID
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers
import ru.miveralta.assistant.api.model.PrivacyRequestView
import ru.miveralta.assistant.api.model.PrivacyUsage
import ru.miveralta.assistant.api.model.UuidSerializer

@Serializable
data class PrivacyDeletionReceipt(
    val userId: UUID,
    val response: PrivacyRequestView,
)

internal enum class PrivacyError {
    NETWORK,
    RATE_LIMITED,
    SESSION_REQUIRED,
    SERVER,
    LOCAL_STORAGE,
    DELETION_RECEIPT_SAVE,
    EXPORT_DOWNLOAD,
}

internal data class PrivacyUiState(
    val owner: UUID? = null,
    val usage: PrivacyUsage? = null,
    val exportRequest: PrivacyRequestView? = null,
    val deletionRequest: PrivacyRequestView? = null,
    val deletionConfirmed: PrivacyRequestView? = null,
    val exportRequestId: UUID? = null,
    val deletionRequestId: UUID? = null,
    val loading: Boolean = false,
    val busy: Boolean = false,
    val exportDownloading: Boolean = false,
    val exportSaved: Boolean = false,
    val exportIdempotencyKey: UUID? = null,
    val deletionIdempotencyKey: UUID? = null,
    val error: PrivacyError? = null,
)
