package ru.miveralta.assistant.ui

import androidx.compose.foundation.layout.Column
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
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicReference
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import ru.miveralta.assistant.NotificationOpenEvent
import ru.miveralta.assistant.NotificationOpenEvents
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
        val targets = listOf(UUID.randomUUID(), UUID.randomUUID())
        val refreshed = CopyOnWriteArrayList<UUID>()
        val events = NotificationOpenEvents()

        composeRule.setContent {
            var currentEvent by remember { mutableStateOf<NotificationOpenEvent?>(null) }
            Column {
                NotificationRefreshEffect(owner, currentEvent) { _, notificationId ->
                    if (notificationId != null) refreshed.add(notificationId)
                }
                Button(onClick = { currentEvent = events.next(targets[0]) }) {
                    Text("Open first notification")
                }
                Button(onClick = { currentEvent = events.next(targets[1]) }) {
                    Text("Open second notification")
                }
            }
        }

        composeRule.onNodeWithText("Open first notification").performClick()
        composeRule.waitUntil(timeoutMillis = 5_000) { refreshed.size == 1 }
        composeRule.onNodeWithText("Open second notification").performClick()
        composeRule.waitUntil(timeoutMillis = 5_000) { refreshed.size == 2 }
        composeRule.runOnIdle {
            assertEquals(targets, refreshed.toList())
        }
    }

    @Test
    fun reopeningSameNotificationRefreshesTheSameTargetTwice() {
        val owner = UUID.randomUUID()
        val targetId = UUID.randomUUID()
        val refreshed = CopyOnWriteArrayList<UUID>()
        val opened = CopyOnWriteArrayList<Long>()
        val events = NotificationOpenEvents()

        composeRule.setContent {
            var currentEvent by remember { mutableStateOf<NotificationOpenEvent?>(null) }
            NotificationRefreshEffect(owner, currentEvent) { _, notificationId ->
                if (notificationId != null) refreshed.add(notificationId)
            }
            Button(onClick = {
                val event = events.next(targetId)
                opened.add(event.sequence)
                currentEvent = event
            }) { Text("Open notification") }
        }

        composeRule.onNodeWithText("Open notification").performClick()
        composeRule.onNodeWithText("Open notification").performClick()
        composeRule.waitUntil(timeoutMillis = 5_000) { refreshed.isNotEmpty() }
        composeRule.runOnIdle {
            assertEquals(listOf(targetId, targetId), refreshed.toList())
            assertEquals(listOf(1L, 2L), opened.toList())
        }
    }
}
