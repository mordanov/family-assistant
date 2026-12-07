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
import ru.miveralta.assistant.api.model.KitchenRecipeDetails
import ru.miveralta.assistant.api.model.KitchenRecipeRef
import ru.miveralta.assistant.api.model.RecipeIngredient
import ru.miveralta.assistant.api.model.RecipePayload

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
            "Kitchen changed this recipe. Your private edits are kept; refresh the current version before trying again.",
        ).assertIsDisplayed()
    }

    @Test
    fun refreshedKitchenVersionAndContentAreShownBesideThePendingEdit() {
        composeRule.setContent {
            KitchenRecipeRefreshNotice(
                KitchenRecipeDetails(
                    reference = KitchenRecipeRef(
                        recipeId = 91,
                        version = 5,
                        visibility = "family",
                        canonicalUrl = "https://kitchen.example/recipes/91",
                    ),
                    recipe = RecipePayload(
                        title = "Current Kitchen soup",
                        description = "Updated family soup",
                        ingredients = listOf(
                            RecipeIngredient(name = "updated lentils", quantity = "2", unit = "cups"),
                        ),
                        instructions = listOf("Use the updated ingredient"),
                        preparationMinutes = 10,
                        cookingMinutes = 25,
                        categories = listOf("soup"),
                        visibility = "family",
                        attribution = "Family recipe",
                    ),
                ),
            )
        }

        composeRule.onNodeWithText("Current Kitchen version 5. Your private edits are unchanged; review both and confirm before updating.")
            .assertIsDisplayed()
        composeRule.onNodeWithText("Current Kitchen title: Current Kitchen soup").assertIsDisplayed()
        composeRule.onNodeWithText("Current Kitchen visibility: family").assertIsDisplayed()
        composeRule.onNodeWithText("Current Kitchen description: Updated family soup").assertIsDisplayed()
        composeRule.onNodeWithText("Current Kitchen ingredients: 2 cups updated lentils").assertIsDisplayed()
        composeRule.onNodeWithText("Current Kitchen instructions: Use the updated ingredient")
            .assertIsDisplayed()
        composeRule.onNodeWithText("Current Kitchen preparation time: 10 min").assertIsDisplayed()
        composeRule.onNodeWithText("Current Kitchen cooking time: 25 min").assertIsDisplayed()
        composeRule.onNodeWithText("Current Kitchen categories: soup").assertIsDisplayed()
        composeRule.onNodeWithText("Current Kitchen attribution: Family recipe").assertIsDisplayed()
    }

    @Test
    fun failedRefreshExplainsThatThePendingDraftAndVersionWereKept() {
        composeRule.setContent { RecipeRefreshFailureNotice() }

        composeRule.onNodeWithText(
            "Could not refresh Kitchen. Your pending edits and saved version are unchanged.",
        ).assertIsDisplayed()
    }
}
