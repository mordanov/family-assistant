package ru.miveralta.assistant

import android.app.Application
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment

@RunWith(RobolectricTestRunner::class)
class PrivacyRequestStoreTest {
    @Test
    fun requestIdsAndRetryKeysSurviveRestartOnlyForTheirOwner() {
        val context: Application = RuntimeEnvironment.getApplication()
        context.getSharedPreferences("privacy_requests", 0).edit().clear().commit()
        val owner = UUID.fromString("0193a1b2-0000-7000-8000-0000000000a0")
        val saved = SavedPrivacyRequests(
            exportRequestId = UUID.fromString("0193a1b2-0000-7000-8000-0000000000a1"),
            deletionRequestId = UUID.fromString("0193a1b2-0000-7000-8000-0000000000a2"),
            exportIdempotencyKey = UUID.fromString("0193a1b2-0000-7000-8000-0000000000a3"),
            deletionIdempotencyKey = UUID.fromString("0193a1b2-0000-7000-8000-0000000000a4"),
        )

        PrivacyRequestStore(context).save(owner, saved)

        assertEquals(saved, PrivacyRequestStore(context).load(owner))
        assertEquals(SavedPrivacyRequests(), PrivacyRequestStore(context).load(UUID.randomUUID()))
        context.getSharedPreferences("privacy_requests", 0).edit().clear().commit()
    }
}
