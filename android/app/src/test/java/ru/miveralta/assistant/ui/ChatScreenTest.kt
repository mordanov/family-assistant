package ru.miveralta.assistant.ui

import java.io.IOException
import java.time.Instant
import java.util.UUID
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTextInput
import androidx.compose.foundation.layout.Column
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import ru.miveralta.assistant.api.model.ActionDetail
import ru.miveralta.assistant.api.model.Interaction
import ru.miveralta.assistant.api.model.InteractionOption
import ru.miveralta.assistant.api.model.InteractionStatus
import ru.miveralta.assistant.api.model.InteractionType
import ru.miveralta.assistant.api.model.ProposedAction
import ru.miveralta.assistant.api.model.RecordRef
import ru.miveralta.assistant.api.model.RecordType
import ru.miveralta.assistant.api.model.SearchHit
import ru.miveralta.assistant.api.model.ResolveRequest
import ru.miveralta.assistant.InboxUiState

@RunWith(RobolectricTestRunner::class)
class ChatScreenTest {
    @get:Rule
    val composeRule = createAndroidComposeRule<ComposeTestActivity>()

    @Test
    fun sendRequiresNonblankText() {
        val draft = mutableStateOf("")
        composeRule.setContent {
            ChatComposer(draft.value, { draft.value = it }, onSend = {})
        }

        composeRule.onNodeWithText("Message").assertIsDisplayed()
        composeRule.onNodeWithText("Send").assertIsNotEnabled()
        composeRule.onNodeWithTag("chat-input").performTextInput("  ")
        composeRule.onNodeWithText("Send").assertIsNotEnabled()
        composeRule.onNodeWithTag("chat-input").performTextInput("remember milk")
        composeRule.onNodeWithText("Send").assertIsEnabled()
    }

    @Test
    fun chatComposerLabelsRemainAccessibleAtLargeFontScale() {
        composeRule.setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(LocalDensity provides Density(density.density, fontScale = 1.5f)) {
                ChatComposer("", {}, onSend = {})
            }
        }

        composeRule.onNodeWithText("Message").assertIsDisplayed()
        composeRule.onNodeWithText("Send").assertIsDisplayed()
    }

    @Test
    fun voiceRecordingAndPreviewExposeLabeledControls() {
        val recording = mutableStateOf(true)
        composeRule.setContent {
            Column {
                VoiceCaptureControls(
                    recording = recording.value,
                    hasPreview = !recording.value,
                    playing = false,
                    enabled = true,
                    onStop = {},
                    onCancel = {},
                    onPlay = {},
                    onSend = {},
                )
            }

            @Test
            fun inboxShowsAndInvokesRelationshipLoadMoreWhenAnotherPageExists() {
                val loaded = mutableStateOf(false)
                composeRule.setContent {
                    InboxLoadMoreRelationships(
                        state = InboxUiState(nextRelationshipsCursor = "next-page"),
                        onLoadMore = { loaded.value = true },
                    )
                }

                composeRule.onNodeWithText("Load more suggestions").assertIsDisplayed().performClick()
                composeRule.runOnIdle { assertTrue(loaded.value) }
            }
        }
        composeRule.onNodeWithText("Stop").assertIsDisplayed()
        composeRule.onNodeWithText("Cancel").assertIsDisplayed()

        composeRule.runOnIdle { recording.value = false }
        composeRule.onNodeWithText("Play preview").assertIsDisplayed()
        composeRule.onNodeWithText("Send recording").assertIsDisplayed()
    }

    @Test
    fun confirmationShowsConsequencesAndSubmitsExactDigestOrRejection() {
        val resolved = mutableStateOf<ResolveRequest?>(null)
        val rejected = mutableStateOf<ResolveRequest?>(null)
        val interaction = Interaction(
            id = UUID(0, 10),
            conversationId = UUID(0, 11),
            type = InteractionType.CONFIRMATION,
            status = InteractionStatus.PENDING,
            prompt = "Add this reminder?",
            proposedAction = ProposedAction(
                intent = "create_reminder",
                summary = "Create a reminder for tomorrow",
                details = listOf(ActionDetail("When", "Tomorrow")),
                actionDigest = "action-fingerprint",
            ),
            createdAt = Instant.parse("2026-12-07T10:00:00Z"),
            expiresAt = Instant.parse("2026-12-08T10:00:00Z"),
        )
        composeRule.setContent {
            Column {
                InteractionCard(interaction, onResolve = { request, _ -> resolved.value = request })
                InteractionCard(
                    interaction.copy(
                        id = UUID(0, 12),
                        proposedAction = interaction.proposedAction?.copy(summary = "Second confirmation"),
                    ),
                    onResolve = { request, _ -> rejected.value = request },
                )
            }
        }

        composeRule.onNodeWithText("Create a reminder for tomorrow").assertIsDisplayed()
        composeRule.onAllNodesWithText("Confirm")[0].performClick()
        composeRule.onNodeWithText("Reject").performClick()
        composeRule.runOnIdle {
            assertEquals(ResolveRequest.Confirm("action-fingerprint"), resolved.value)
            assertEquals(ResolveRequest.Reject, rejected.value)
        }
    }

    @Test
    fun choiceSubmitsTheSelectedOptionId() {
        val resolved = mutableStateOf<ResolveRequest?>(null)
        val interaction = Interaction(
            id = UUID(0, 20),
            conversationId = UUID(0, 21),
            type = InteractionType.CHOICE,
            status = InteractionStatus.PENDING,
            prompt = "Which plan?",
            options = listOf(InteractionOption("weekend", "Weekend")),
            createdAt = Instant.parse("2026-12-07T10:00:00Z"),
            expiresAt = Instant.parse("2026-12-08T10:00:00Z"),
        )
        composeRule.setContent {
            InteractionCard(interaction, onResolve = { request, _ -> resolved.value = request })
        }

        composeRule.onNodeWithText("Weekend").performClick()
        composeRule.runOnIdle {
            assertEquals(ResolveRequest.Choose("weekend"), resolved.value)
        }
    }

    @Test
    fun chatIsTheSelectedHomeDestinationAndDrawerCanOpenSearch() {
        val selected = mutableStateOf(HomeDestination.CHAT)
        composeRule.setContent {
            MaterialTheme {
                HomeDrawer(
                    selected = selected.value,
                    displayName = "Anna",
                    familyName = "Family",
                    onSelect = { selected.value = it },
                    onSignOut = {},
                )
            }
        }

        composeRule.onNodeWithText("Chat").assertIsSelected()
        composeRule.onAllNodesWithText("Dashboard").assertCountEquals(0)
        composeRule.onAllNodesWithText("Admin").assertCountEquals(0)
        composeRule.onNodeWithText("Search").performClick()
        composeRule.runOnIdle { assertEquals(HomeDestination.SEARCH, selected.value) }
    }

    @Test
    fun moviesIsAvailableFromTheHomeDrawer() {
        val selected = mutableStateOf(HomeDestination.CHAT)
        composeRule.setContent {
            MaterialTheme {
                HomeDrawer(
                    selected = selected.value,
                    displayName = "Anna",
                    familyName = "Family",
                    onSelect = { selected.value = it },
                    onSignOut = {},
                )
            }
        }

        composeRule.onNodeWithText("Movies").performScrollTo().performClick()
        composeRule.runOnIdle { assertEquals(HomeDestination.MOVIES, selected.value) }
    }

    @Test
    fun searchResultSelectionReturnsItsAuthorizedCaptureId() {
        val captureId = UUID(0, 30)
        val selected = mutableStateOf<UUID?>(null)
        val hit = SearchHit(
            captureId = captureId,
            title = "Weekend trip",
            snippet = "Madrid in September",
            score = 0.9,
            createdAt = Instant.parse("2026-12-07T10:00:00Z"),
            record = RecordRef(RecordType.CAPTURE, captureId, "Weekend trip"),
        )
        composeRule.setContent {
            MaterialTheme {
                SearchResultCard(hit) { selected.value = it.captureId }
            }
        }

        composeRule.onNodeWithText("Weekend trip").performClick()
        composeRule.runOnIdle { assertEquals(captureId, selected.value) }
    }

    @Test
    fun retryingTheSameConfirmationReusesItsIdempotencyKey() {
        val keys = mutableListOf<UUID>()
        var attempts = 0
        val interaction = Interaction(
            id = UUID(0, 40),
            conversationId = UUID(0, 41),
            type = InteractionType.CONFIRMATION,
            status = InteractionStatus.PENDING,
            prompt = "Add this reminder?",
            proposedAction = ProposedAction(
                intent = "create_reminder",
                summary = "Create a reminder",
                details = emptyList(),
                actionDigest = "action-fingerprint",
            ),
            createdAt = Instant.parse("2026-12-07T10:00:00Z"),
            expiresAt = Instant.parse("2026-12-08T10:00:00Z"),
        )
        composeRule.setContent {
            InteractionCard(interaction) { _, key ->
                keys += key
                if (attempts++ == 0) throw IOException("offline")
            }
        }

        composeRule.onNodeWithText("Confirm").performClick()
        composeRule.waitUntil(10_000) {
            composeRule.onAllNodesWithText("Could not send your response. Try again.")
                .fetchSemanticsNodes().isNotEmpty()
        }
        composeRule.onNodeWithText("Confirm").performClick()
        composeRule.waitUntil(10_000) {
            composeRule.onAllNodesWithText("Resolved").fetchSemanticsNodes().isNotEmpty()
        }

        assertEquals(2, keys.size)
        assertEquals(keys.first(), keys.last())
    }
}
