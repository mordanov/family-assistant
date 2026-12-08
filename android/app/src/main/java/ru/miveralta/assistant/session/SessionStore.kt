@file:UseSerializers(InstantSerializer::class, OffsetDateTimeSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.session

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import java.time.Instant
import java.util.UUID
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers
import ru.miveralta.assistant.api.model.ApiJson
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.api.model.InstantSerializer
import ru.miveralta.assistant.api.model.OffsetDateTimeSerializer
import ru.miveralta.assistant.api.model.UuidSerializer
import ru.miveralta.assistant.PrivacyDeletionReceipt

/** An enrollment request this device is waiting on; kept so a restart resumes the wait. */
@Serializable
data class PendingEnrollment(
    val requestId: UUID,
    val code: String,
    val pollingToken: String,
    val expiresAt: Instant,
    val displayName: String,
)

/** Encrypted identity state plus a deletion receipt retained until the user acknowledges it. */
@Serializable
data class StoredCredentials(
    val session: DeviceSession? = null,
    val pending: PendingEnrollment? = null,
    val privacyDeletionReceipt: PrivacyDeletionReceipt? = null,
)

interface SessionStore {
    fun load(): StoredCredentials
    fun save(credentials: StoredCredentials)
    fun savePrivacyDeletionReceipt(receipt: PrivacyDeletionReceipt?)
}

class InMemorySessionStore(private var value: StoredCredentials = StoredCredentials()) : SessionStore {
    override fun load() = value
    override fun save(credentials: StoredCredentials) {
        value = credentials.copy(privacyDeletionReceipt = value.privacyDeletionReceipt)
    }

    override fun savePrivacyDeletionReceipt(receipt: PrivacyDeletionReceipt?) {
        value = value.copy(privacyDeletionReceipt = receipt)
    }
}

/**
 * Stores credentials in app-private preferences, encrypted with an AES-GCM key that never leaves
 * the Android Keystore. Unreadable data (for example after a key reset) is treated as signed out.
 */
class KeystoreSessionStore(context: Context) : SessionStore {
    private val prefs = context.getSharedPreferences("credentials", Context.MODE_PRIVATE)

    override fun load(): StoredCredentials {
        val stored = prefs.getString(KEY_BLOB, null) ?: return StoredCredentials()
        return runCatching {
            val bytes = Base64.decode(stored, Base64.NO_WRAP)
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, IV_BYTES))
            val plain = cipher.doFinal(bytes, IV_BYTES, bytes.size - IV_BYTES)
            ApiJson.lenient.decodeFromString<StoredCredentials>(plain.decodeToString())
        }.getOrElse { StoredCredentials() }
    }

    override fun save(credentials: StoredCredentials) {
        saveEncrypted(credentials.copy(privacyDeletionReceipt = load().privacyDeletionReceipt))
    }

    override fun savePrivacyDeletionReceipt(receipt: PrivacyDeletionReceipt?) {
        saveEncrypted(load().copy(privacyDeletionReceipt = receipt))
    }

    private fun saveEncrypted(credentials: StoredCredentials) {
        if (
            credentials.session == null &&
            credentials.pending == null &&
            credentials.privacyDeletionReceipt == null
        ) {
            check(prefs.edit().remove(KEY_BLOB).commit()) {
                "Could not remove encrypted session state"
            }
            return
        }
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val encrypted = cipher.iv + cipher.doFinal(
            ApiJson.lenient.encodeToString(StoredCredentials.serializer(), credentials).encodeToByteArray(),
        )
        check(
            prefs.edit().putString(KEY_BLOB, Base64.encodeToString(encrypted, Base64.NO_WRAP)).commit(),
        ) {
            "Could not persist encrypted session state"
        }
    }

    private fun key(): SecretKey {
        val keyStore = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        (keyStore.getKey(KEY_ALIAS, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        generator.init(
            KeyGenParameterSpec.Builder(KEY_ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return generator.generateKey()
    }

    private companion object {
        const val ANDROID_KEYSTORE = "AndroidKeyStore"
        const val KEY_ALIAS = "miveralta_credentials"
        const val KEY_BLOB = "blob"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val IV_BYTES = 12
    }
}
