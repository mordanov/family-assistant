package ru.miveralta.assistant.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import java.time.Instant
import java.time.OffsetDateTime
import java.util.UUID
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import ru.miveralta.assistant.api.model.GoogleCalendar
import ru.miveralta.assistant.api.model.GoogleCalendarAction
import ru.miveralta.assistant.api.model.GoogleCalendarActionOperation
import ru.miveralta.assistant.api.model.GoogleCalendarActionScope
import ru.miveralta.assistant.api.model.GoogleCalendarActionStatus
import ru.miveralta.assistant.api.model.GoogleCalendarEvent

@RunWith(org.robolectric.RobolectricTestRunner::class)
class CalendarActionReviewTest {
    @get:Rule
    val composeRule = createAndroidComposeRule<ComposeTestActivity>()

    @Test
    fun confirmationShowsAccountCalendarBeforeAfterScopeAndConflicts() {
        var confirmed = false
        val before = event(
            id = "weekly-occurrence",
            summary = "Piano lesson",
            start = "2027-01-02T10:00:00+01:00",
            end = "2027-01-02T11:00:00+01:00",
            recurring = "weekly-series",
        )
        val action = GoogleCalendarAction(
            id = UUID.fromString("0193a1b2-0000-7000-8000-000000000053"),
            operation = GoogleCalendarActionOperation.RESCHEDULE,
            status = GoogleCalendarActionStatus.PENDING,
            actionDigest = "b".repeat(64),
            expiresAt = Instant.parse("2027-01-02T09:00:00Z"),
            calendar = GoogleCalendar(
                id = UUID.fromString("0193a1b2-0000-7000-8000-000000000052"),
                summary = "Family",
                timezone = "Europe/Madrid",
                accessRole = "writer",
                sharingEnabled = false,
                actionsEnabled = true,
                canEnableActions = true,
            ),
            scope = GoogleCalendarActionScope.SERIES,
            beforeEvent = before,
            proposedSummary = "Piano lesson",
            proposedStartAt = OffsetDateTime.parse("2027-01-02T12:00:00+01:00"),
            proposedEndAt = OffsetDateTime.parse("2027-01-02T13:00:00+01:00"),
            proposedTimezone = "Europe/Madrid",
            conflicts = listOf(
                event(
                    id = "other-event",
                    summary = "School pickup",
                    start = "2027-01-02T12:30:00+01:00",
                    end = "2027-01-02T13:00:00+01:00",
                ),
            ),
        )

        composeRule.setContent {
            MaterialTheme {
                CalendarActionReviewDialog(
                    action = action,
                    accountEmail = "anna@example.test",
                    saving = false,
                    onConfirm = { confirmed = true },
                    onDismiss = {},
                )
            }
        }

        composeRule.onNodeWithText("anna@example.test", substring = true).assertIsDisplayed()
        composeRule.onNodeWithText("Family").assertIsDisplayed()
        composeRule.onAllNodesWithText("Piano lesson").assertCountEquals(2)
        composeRule.onNodeWithText("2027-01-02T10:00+01:00", substring = true)
            .assertExists()
        composeRule.onNodeWithText("2027-01-02T12:00+01:00", substring = true)
            .assertExists()
        composeRule.onNodeWithText("Entire series").assertExists()
        composeRule.onNodeWithText("School pickup", substring = true).assertExists()
        composeRule.onNodeWithText("Confirm calendar action").performClick()
        composeRule.runOnIdle { assertTrue(confirmed) }
    }

    private fun event(
        id: String,
        summary: String,
        start: String,
        end: String,
        recurring: String? = null,
    ) = GoogleCalendarEvent(
        eventId = id,
        summary = summary,
        startAt = OffsetDateTime.parse(start),
        endAt = OffsetDateTime.parse(end),
        timezone = "Europe/Madrid",
        etag = "\"$id-etag\"",
        recurringEventId = recurring,
    )
}
