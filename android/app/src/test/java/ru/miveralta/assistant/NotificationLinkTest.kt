package ru.miveralta.assistant

import android.content.Intent
import android.net.Uri
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class NotificationLinkTest {
    @Test
    fun routesOnlyOpaqueNotificationIdsFromTheAssistantScheme() {
        val id = UUID.fromString("0193a1b2-0000-7000-8000-000000000030")

        assertEquals(
            id,
            notificationIdFromIntent(Intent.ACTION_VIEW, Uri.parse("miveralta://notification/$id")),
        )
        assertNull(
            notificationIdFromIntent(Intent.ACTION_VIEW, Uri.parse("https://example.com/$id")),
        )
        assertNull(
            notificationIdFromIntent(Intent.ACTION_SEND, Uri.parse("miveralta://notification/$id")),
        )
    }
}
