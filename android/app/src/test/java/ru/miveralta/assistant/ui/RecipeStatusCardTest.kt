package ru.miveralta.assistant.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithText
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import ru.miveralta.assistant.R

@RunWith(RobolectricTestRunner::class)
class RecipeStatusCardTest {
    @get:Rule
    val composeRule = createAndroidComposeRule<ComposeTestActivity>()

    @Test
    fun versionConflictsHaveDistinctNotSavedGuidance() {
        assertEquals(R.string.recipe_version_conflict, recipeFailureStatus("version_conflict"))
        assertEquals(R.string.recipe_not_saved, recipeFailureStatus("kitchen_unavailable"))
        assertEquals(null, recipeFailureStatus(null))
    }

    @Test
    fun versionConflictShowsPrivateDraftGuidance() {
        composeRule.setContent { RecipeFailureNotice("version_conflict") }

        composeRule.onNodeWithText(
            "Kitchen changed this recipe. Your private edits are kept; revise or retry after reviewing Kitchen.",
        ).assertIsDisplayed()
    }
}
