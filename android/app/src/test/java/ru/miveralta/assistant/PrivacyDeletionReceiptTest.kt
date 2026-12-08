package ru.miveralta.assistant

import java.time.OffsetDateTime
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import ru.miveralta.assistant.api.model.ApiJson
import ru.miveralta.assistant.api.model.PartnerDataProvider
import ru.miveralta.assistant.api.model.PrivacyOperation
import ru.miveralta.assistant.api.model.PrivacyRequestStatus
import ru.miveralta.assistant.api.model.PrivacyRequestView
import ru.miveralta.assistant.api.model.PrivacyScope
import ru.miveralta.assistant.session.InMemorySessionStore
import ru.miveralta.assistant.session.StoredCredentials
import ru.miveralta.assistant.testing.session

class PrivacyDeletionReceiptTest {
    @Test
    fun deletionReceiptSurvivesSessionClearingUntilExplicitlyAcknowledged() {
        val receipt = PrivacyDeletionReceipt(
            userId = UUID.fromString("0193a1b2-0000-7000-8000-0000000000b0"),
            response = PrivacyRequestView(
                id = UUID.fromString("0193a1b2-0000-7000-8000-0000000000b1"),
                operation = PrivacyOperation.DELETE,
                scope = PrivacyScope.USER,
                status = PrivacyRequestStatus.PENDING,
                actionDigest = "a".repeat(64),
                failureCode = null,
                partnerDataRemaining = listOf(PartnerDataProvider.MOVIES),
                createdAt = OffsetDateTime.parse("2026-12-08T10:00:00Z"),
                completedAt = null,
            ),
        )
        val store = InMemorySessionStore()
        val encoded = ApiJson.lenient.encodeToString(
            StoredCredentials.serializer(),
            StoredCredentials(privacyDeletionReceipt = receipt),
        )
        assertEquals(
            receipt,
            ApiJson.lenient.decodeFromString<StoredCredentials>(encoded).privacyDeletionReceipt,
        )

        store.savePrivacyDeletionReceipt(receipt)
        store.save(StoredCredentials(session = session()))
        store.save(StoredCredentials())

        assertEquals(receipt, store.load().privacyDeletionReceipt)
        store.savePrivacyDeletionReceipt(null)
        assertNull(store.load().privacyDeletionReceipt)
    }
}
