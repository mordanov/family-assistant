package ru.miveralta.assistant.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import java.time.Instant
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import ru.miveralta.assistant.GoogleIntegrationError
import ru.miveralta.assistant.GoogleCalendarEntry
import ru.miveralta.assistant.GoogleIntegrationUiState
import ru.miveralta.assistant.api.model.GoogleCalendar
import ru.miveralta.assistant.api.model.GoogleConnection
import ru.miveralta.assistant.api.model.GoogleConnectionStatus
import ru.miveralta.assistant.api.model.GoogleIntegrationStatus
import ru.miveralta.assistant.api.model.GoogleProviderStatus

@RunWith(org.robolectric.RobolectricTestRunner::class)
class GoogleIntegrationScreenTest {
    @get:Rule
    val composeRule = createAndroidComposeRule<ComposeTestActivity>()

    @Test
    fun showsAccountAndCalendarPermissionsAndDisablesUnsupportedActions() {
        val connectionId = UUID.fromString("0193a1b2-0000-7000-8000-000000000061")
        val calendarId = UUID.fromString("0193a1b2-0000-7000-8000-000000000062")
        var permissionChange: Pair<UUID, Boolean>? = null
        val state = GoogleIntegrationUiState(
            status = GoogleIntegrationStatus(
                status = GoogleProviderStatus.CONNECTED,
                connections = listOf(
                    GoogleConnection(
                        id = connectionId,
                        email = "anna@example.test",
                        status = GoogleConnectionStatus.CONNECTED,
                        connectedAt = Instant.parse("2026-12-08T10:00:00Z"),
                    ),
                ),
            ),
            calendars = listOf(
                GoogleCalendarEntry(
                    connectionId = connectionId,
                    calendar = GoogleCalendar(
                        id = calendarId,
                        summary = "Family",
                        timezone = "Europe/Madrid",
                        accessRole = "reader",
                        sharingEnabled = false,
                        actionsEnabled = false,
                        canEnableActions = false,
                    ),
                ),
            ),
        )

        composeRule.setContent {
            MaterialTheme {
                GoogleIntegrationScreenContent(
                    state = state,
                    onConnect = {},
                    onRetry = {},
                    onRefreshCalendars = {},
                    onSharingChanged = { entry, enabled ->
                        permissionChange = entry.calendar.id to enabled
                    },
                    onActionsChanged = { _, _ -> },
                    onDisconnect = {},
                )
            }
        }

        composeRule.onNodeWithText("anna@example.test").assertIsDisplayed()
        composeRule.onNodeWithText("Family").assertIsDisplayed()
        composeRule.onNodeWithText("Share calendar with family").performScrollTo().assertIsDisplayed()
        composeRule.onNodeWithTag("google-calendar-actions-$calendarId").assertIsNotEnabled()
        composeRule.onNodeWithTag("google-calendar-sharing-$calendarId").performClick()
        composeRule.runOnIdle {
            assertEquals(calendarId to true, permissionChange)
        }
    }

    @Test
    fun unavailableStateOffersRetryWithoutLosingTheError() {
        composeRule.setContent {
            MaterialTheme {
                GoogleIntegrationScreenContent(
                    state = GoogleIntegrationUiState(loading = false, error = GoogleIntegrationError.NETWORK),
                    onConnect = {},
                    onRetry = {},
                    onRefreshCalendars = {},
                    onSharingChanged = { _, _ -> },
                    onActionsChanged = { _, _ -> },
                    onDisconnect = {},
                )
            }
        }

        composeRule.onNodeWithText("Google Calendar is unavailable. Check your connection and try again.")
            .assertIsDisplayed()
        composeRule.onNodeWithText("Retry").assertIsDisplayed()
    }

    @Test
    fun revocationPendingShowsRetryDisconnectWithoutCalendarPermissions() {
        val connectionId = UUID.fromString("0193a1b2-0000-7000-8000-000000000071")
        val calendarId = UUID.fromString("0193a1b2-0000-7000-8000-000000000072")
        var disconnectRequested: UUID? = null
        val state = GoogleIntegrationUiState(
            status = GoogleIntegrationStatus(
                status = GoogleProviderStatus.ERROR,
                connections = listOf(
                    GoogleConnection(
                        id = connectionId,
                        email = "anna@example.test",
                        status = GoogleConnectionStatus.REVOCATION_PENDING,
                        connectedAt = Instant.parse("2026-12-08T10:00:00Z"),
                    ),
                ),
            ),
            calendars = listOf(
                GoogleCalendarEntry(
                    connectionId = connectionId,
                    calendar = GoogleCalendar(
                        id = calendarId,
                        summary = "Family",
                        accessRole = "reader",
                        sharingEnabled = true,
                        actionsEnabled = true,
                        canEnableActions = true,
                    ),
                ),
            ),
        )

        composeRule.setContent {
            MaterialTheme {
                GoogleIntegrationScreenContent(
                    state = state,
                    onConnect = {},
                    onRetry = {},
                    onRefreshCalendars = {},
                    onSharingChanged = { _, _ -> },
                    onActionsChanged = { _, _ -> },
                    onDisconnect = { disconnectRequested = it },
                )
            }
        }

        composeRule.onNodeWithText("Disconnecting Google account").assertIsDisplayed()
        composeRule.onNodeWithText("Family").assertDoesNotExist()
        composeRule.onNodeWithText("Share calendar with family").assertDoesNotExist()
        composeRule.onNodeWithTag("google-calendar-sharing-$calendarId").assertDoesNotExist()
        composeRule.onNodeWithTag("google-calendar-actions-$calendarId").assertDoesNotExist()
        composeRule.onNodeWithText("Retry disconnect").performScrollTo().performClick()
        composeRule.runOnIdle {
            assertEquals(connectionId, disconnectRequested)
        }
    }
}
