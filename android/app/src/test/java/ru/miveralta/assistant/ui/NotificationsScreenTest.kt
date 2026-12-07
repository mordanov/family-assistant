package ru.miveralta.assistant.ui

import androidx.compose.material3.Button
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTextReplacement
import androidx.compose.ui.test.performClick
import java.util.concurrent.atomic.AtomicReference
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import ru.miveralta.assistant.NotificationTargetStatus
import ru.miveralta.assistant.api.model.NotificationPreferences

@RunWith(RobolectricTestRunner::class)
class NotificationsScreenTest {
    @get:Rule
    val composeRule = createAndroidComposeRule<ComposeTestActivity>()

    @Test
    fun timezoneAndQuietHoursCanBeEditedAndPermissionDenialIsExplained() {
        val saved = AtomicReference<NotificationPreferences?>()
        composeRule.setContent {
            NotificationPreferencesCard(
                preferences = NotificationPreferences(
                    pushEnabled = true,
                    timezone = "Europe/Madrid",
                    quietStart = null,
                    quietEnd = null,
                ),
                permissionGranted = false,
                onSave = saved::set,
                onRequestPermission = {},
            )
        }

        composeRule.onNodeWithTag("notification-timezone").performTextReplacement("Asia/Tokyo")
        composeRule.onNodeWithTag("notification-quiet-start").performTextReplacement("22:00")
        composeRule.onNodeWithTag("notification-quiet-end").performTextReplacement("07:00")
        composeRule.onNodeWithTag("notification-preferences-save").performClick()

        composeRule.runOnIdle {
            assertEquals(
                NotificationPreferences(
                    pushEnabled = true,
                    timezone = "Asia/Tokyo",
                    quietStart = "22:00",
                    quietEnd = "07:00",
                ),
                saved.get(),
            )
        }
        composeRule.onNodeWithText(
            "Android notification permission is denied; push delivery is off.",
        ).assertIsDisplayed()
    }

    @Test
    fun disabledPushPreferenceShowsExplicitGuidance() {
        composeRule.setContent {
            NotificationPreferencesCard(
                preferences = NotificationPreferences(
                    pushEnabled = false,
                    timezone = "Europe/Madrid",
                    quietStart = null,
                    quietEnd = null,
                ),
                permissionGranted = true,
                onSave = {},
                onRequestPermission = {},
            )
        }

        composeRule.onNodeWithText("Push delivery is disabled in your preferences.").assertIsDisplayed()
        composeRule.onNodeWithTag("notification-push-switch").assertIsDisplayed()
    }

    @Test
    fun missingDeepLinkTargetShowsAnExplicitNotFoundState() {
        composeRule.setContent {
            NotificationTargetNotice(NotificationTargetStatus.NOT_FOUND)
        }

        composeRule.onNodeWithText(
            "This notification is unavailable or no longer accessible.",
        ).assertIsDisplayed()
    }

    @Test
    fun notificationOpenedWhileScreenIsMountedTriggersTargetRefresh() {
        val owner = UUID.randomUUID()
        val targetId = UUID.randomUUID()
        val refreshed = AtomicReference<UUID?>()

        composeRule.setContent {
            var currentTarget by remember { mutableStateOf<UUID?>(null) }
            NotificationRefreshEffect(owner, currentTarget) { _, notificationId ->
                if (notificationId != null) refreshed.set(notificationId)
            }
            Button(onClick = { currentTarget = targetId }) { Text("Open notification") }
        }

        composeRule.onNodeWithText("Open notification").performClick()
        composeRule.waitUntil(timeoutMillis = 5_000) { refreshed.get() == targetId }
    }
}
