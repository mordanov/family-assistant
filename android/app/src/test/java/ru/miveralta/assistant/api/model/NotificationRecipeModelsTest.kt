package ru.miveralta.assistant.api.model

import java.time.Instant
import java.util.UUID
import kotlinx.serialization.encodeToString
import kotlinx.serialization.decodeFromString
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class NotificationRecipeModelsTest {
    @Test
    fun reminderActionUsesTheVersionedSnakeCaseWireFormat() {
        val action = ReminderAction("snooze", Instant.parse("2026-12-07T10:15:00Z"))

        val json = ApiJson.strict.encodeToString(action)
        val decoded = ApiJson.strict.decodeFromString<ReminderAction>(json)

        assertTrue(json.contains("\"snooze_until\""))
        assertEquals(action, decoded)
    }

    @Test
    fun privateDraftCarriesItsRecipeAndKitchenReference() {
        val draft = RecipeDraft(
            id = UUID.fromString("0193a1b2-0000-7000-8000-000000000030"),
            recipe = RecipePayload(
                title = "Lentil soup",
                ingredients = listOf(RecipeIngredient(name = "lentils", quantity = "1", unit = "cup")),
                instructions = listOf("Simmer"),
                visibility = "private",
            ),
            title = "Lentil soup",
            sourceUrl = "https://recipes.example/lentils",
            visibility = "private",
            status = "saved",
            missingFields = emptyList(),
            partnerRecipeId = 91,
            partnerVersion = 2,
            partnerCanonicalUrl = "https://kitchen.example/recipes/91",
            failureCode = null,
        )

        val json = ApiJson.strict.encodeToString(draft)
        val decoded = ApiJson.strict.decodeFromString<RecipeDraft>(json)

        assertEquals(draft, decoded)
        assertTrue(json.contains("\"partner_recipe_id\""))
    }
}
