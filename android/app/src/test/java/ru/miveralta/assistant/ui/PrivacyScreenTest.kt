package ru.miveralta.assistant.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToIndex
import androidx.compose.ui.test.performScrollTo
import java.time.OffsetDateTime
import java.util.UUID
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import ru.miveralta.assistant.PrivacyUiState
import ru.miveralta.assistant.PrivacyError
import ru.miveralta.assistant.api.model.PartnerDataProvider
import ru.miveralta.assistant.api.model.PrivacyOperation
import ru.miveralta.assistant.api.model.PrivacyRequestStatus
import ru.miveralta.assistant.api.model.PrivacyRequestView
import ru.miveralta.assistant.api.model.PrivacyScope
import ru.miveralta.assistant.api.model.PrivacyUsage

@RunWith(org.robolectric.RobolectricTestRunner::class)
class PrivacyScreenTest {
    @get:Rule
    val composeRule = createAndroidComposeRule<ComposeTestActivity>()

    @Test
    fun completedExportOffersSavingItsArchive() {
        val exportId = UUID.fromString("0193a1b2-0000-7000-8000-000000000090")
        var downloaded: UUID? = null
        val state = PrivacyUiState(exportRequest = request(
            id = exportId,
            operation = PrivacyOperation.EXPORT,
            status = PrivacyRequestStatus.COMPLETED,
        ))

        composeRule.setContent {
            MaterialTheme {
                PrivacyScreenContent(
                    displayName = "Anna",
                    familyName = "Family",
                    state = state,
                    onRefresh = {},
                    onRequestExport = {},
                    onRefreshExport = {},
                    onDownload = { downloaded = it },
                    onRequestDeletion = {},
                    onConfirmDeletion = {},
                    onRetrySaveDeletionReceipt = {},
                    onFinishDeletion = {},
                )
            }
        }

        composeRule.onNodeWithText("Save archive").performScrollTo().assertIsDisplayed().performClick()
        composeRule.runOnIdle { assertEquals(exportId, downloaded) }
    }

    @Test
    fun deletionResultShowsPartnerDataBeforeTheUserSignsOut() {
        val state = PrivacyUiState(
            deletionConfirmed = request(
                id = UUID.fromString("0193a1b2-0000-7000-8000-000000000091"),
                operation = PrivacyOperation.DELETE,
                status = PrivacyRequestStatus.PENDING,
                partners = listOf(PartnerDataProvider.MOVIES),
            ),
        )
        var finished = false

        composeRule.setContent {
            MaterialTheme {
                PrivacyScreenContent(
                    displayName = "Anna",
                    familyName = "Family",
                    state = state,
                    onRefresh = {},
                    onRequestExport = {},
                    onRefreshExport = {},
                    onDownload = {},
                    onRequestDeletion = {},
                    onConfirmDeletion = {},
                    onRetrySaveDeletionReceipt = {},
                    onFinishDeletion = { finished = true },
                )
            }
        }

        composeRule.onNodeWithText("Movie Catalog").performScrollTo().assertIsDisplayed()
        composeRule.runOnIdle {
            assertTrue(composeRule.onAllNodesWithText("Save archive").fetchSemanticsNodes().isEmpty())
        }
        composeRule.onNodeWithText("Done and sign out").performScrollTo().performClick()
        composeRule.runOnIdle { assertTrue(finished) }
    }

    @Test
    fun failedDeletionCanBeRetriedAsANewRequest() {
        var requested = false
        val state = PrivacyUiState(
            usage = PrivacyUsage(0, 100, 0, 200),
            deletionRequest = request(
                id = UUID.fromString("0193a1b2-0000-7000-8000-000000000092"),
                operation = PrivacyOperation.DELETE,
                status = PrivacyRequestStatus.FAILED,
            ),
        )

        composeRule.setContent {
            MaterialTheme {
                PrivacyScreenContent(
                    displayName = "Anna",
                    familyName = "Family",
                    state = state,
                    onRefresh = {},
                    onRequestExport = {},
                    onRefreshExport = {},
                    onDownload = {},
                    onRequestDeletion = { requested = true },
                    onConfirmDeletion = {},
                    onRetrySaveDeletionReceipt = {},
                    onFinishDeletion = {},
                )
            }
        }

        composeRule.onNodeWithTag("privacy-screen-list").performScrollToIndex(3)
        composeRule.onNodeWithText("Try deletion again").performScrollTo().performClick()
        composeRule.onNodeWithText("Continue to review").performClick()
        composeRule.runOnIdle { assertTrue(requested) }
    }

    @Test
    fun failedReceiptPersistenceDoesNotAllowSigningOut() {
        val state = PrivacyUiState(
            deletionConfirmed = request(
                id = UUID.fromString("0193a1b2-0000-7000-8000-000000000093"),
                operation = PrivacyOperation.DELETE,
                status = PrivacyRequestStatus.PENDING,
            ),
            error = PrivacyError.DELETION_RECEIPT_SAVE,
        )

        composeRule.setContent {
            MaterialTheme {
                PrivacyScreenContent(
                    displayName = "Anna",
                    familyName = "Family",
                    state = state,
                    onRefresh = {},
                    onRequestExport = {},
                    onRefreshExport = {},
                    onDownload = {},
                    onRequestDeletion = {},
                    onConfirmDeletion = {},
                    onRetrySaveDeletionReceipt = {},
                    onFinishDeletion = {},
                )
            }
        }

        composeRule.runOnIdle {
            assertTrue(composeRule.onAllNodesWithText("Done and sign out").fetchSemanticsNodes().isEmpty())
        }
    }

    @Test
    fun accountDeletionShowsWarningBeforeCreatingTheFinalConfirmationRequest() {
        var requested = false
        val state = PrivacyUiState(usage = PrivacyUsage(0, 100, 0, 200))

        composeRule.setContent {
            MaterialTheme {
                PrivacyScreenContent(
                    displayName = "Anna",
                    familyName = "Family",
                    state = state,
                    onRefresh = {},
                    onRequestExport = {},
                    onRefreshExport = {},
                    onDownload = {},
                    onRequestDeletion = { requested = true },
                    onConfirmDeletion = {},
                    onRetrySaveDeletionReceipt = {},
                    onFinishDeletion = {},
                )
            }
        }

        composeRule.onNodeWithTag("privacy-screen-list").performScrollToIndex(3)
        composeRule.onNodeWithText("Request account deletion").assertIsDisplayed().performClick()
        composeRule.onNodeWithText(
            "This cannot be undone. Your devices will be signed out, and data owned by you in connected services may remain there. You will review one final confirmation before deletion is queued.",
        ).assertIsDisplayed()
        composeRule.onNodeWithText("Continue to review").performClick()
        composeRule.runOnIdle { assertTrue(requested) }
    }

    private fun request(
        id: UUID,
        operation: PrivacyOperation,
        status: PrivacyRequestStatus,
        partners: List<PartnerDataProvider> = emptyList(),
    ) = PrivacyRequestView(
        id = id,
        operation = operation,
        scope = PrivacyScope.USER,
        status = status,
        actionDigest = if (operation == PrivacyOperation.DELETE) "a".repeat(64) else null,
        failureCode = null,
        partnerDataRemaining = partners,
        createdAt = OffsetDateTime.parse("2026-12-08T10:00:00Z"),
        completedAt = null,
    )
}
