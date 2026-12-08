package ru.miveralta.assistant

import android.content.Context
import java.util.UUID

internal data class SavedPrivacyRequests(
    val exportRequestId: UUID? = null,
    val deletionRequestId: UUID? = null,
    val exportIdempotencyKey: UUID? = null,
    val deletionIdempotencyKey: UUID? = null,
)

internal class PrivacyRequestStoreException : Exception()

internal class PrivacyRequestStore(context: Context) {
    private val preferences = context.applicationContext
        .getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)

    fun load(owner: UUID): SavedPrivacyRequests {
        if (preferences.getString(OWNER_KEY, null) != owner.toString()) {
            return SavedPrivacyRequests()
        }
        return SavedPrivacyRequests(
            exportRequestId = readUuid(EXPORT_REQUEST_KEY),
            deletionRequestId = readUuid(DELETION_REQUEST_KEY),
            exportIdempotencyKey = readUuid(EXPORT_IDEMPOTENCY_KEY),
            deletionIdempotencyKey = readUuid(DELETION_IDEMPOTENCY_KEY),
        )
    }

    fun save(owner: UUID, saved: SavedPrivacyRequests) {
        val editor = preferences.edit().putString(OWNER_KEY, owner.toString())
        editor.putUuid(EXPORT_REQUEST_KEY, saved.exportRequestId)
        editor.putUuid(DELETION_REQUEST_KEY, saved.deletionRequestId)
        editor.putUuid(EXPORT_IDEMPOTENCY_KEY, saved.exportIdempotencyKey)
        editor.putUuid(DELETION_IDEMPOTENCY_KEY, saved.deletionIdempotencyKey)
        if (!editor.commit()) throw PrivacyRequestStoreException()
    }

    private fun readUuid(key: String) = preferences.getString(key, null)
        ?.let { value -> runCatching { UUID.fromString(value) }.getOrNull() }

    private fun android.content.SharedPreferences.Editor.putUuid(key: String, value: UUID?) {
        if (value == null) remove(key) else putString(key, value.toString())
    }

    private companion object {
        const val PREFERENCES_NAME = "privacy_requests"
        const val OWNER_KEY = "owner"
        const val EXPORT_REQUEST_KEY = "export_request"
        const val DELETION_REQUEST_KEY = "deletion_request"
        const val EXPORT_IDEMPOTENCY_KEY = "export_idempotency"
        const val DELETION_IDEMPOTENCY_KEY = "deletion_idempotency"
    }
}
