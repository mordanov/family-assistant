@file:UseSerializers(InstantSerializer::class, UuidSerializer::class)

package ru.miveralta.assistant.api.model

import java.util.UUID
import kotlinx.serialization.Serializable
import kotlinx.serialization.UseSerializers

@Serializable
data class RecipeIngredient(
    val name: String,
    val quantity: String? = null,
    val unit: String? = null,
)

@Serializable
data class RecipeDraft(
    val id: UUID,
    val recipe: RecipePayload,
    val title: String,
    val sourceUrl: String?,
    val visibility: String,
    val status: String,
    val missingFields: List<String>,
    val partnerRecipeId: Long?,
    val partnerVersion: Int?,
    val partnerCanonicalUrl: String?,
    val failureCode: String?,
)

@Serializable
data class RecipePayload(
    val title: String,
    val description: String? = null,
    val ingredients: List<RecipeIngredient> = emptyList(),
    val instructions: List<String> = emptyList(),
    val preparationMinutes: Int? = null,
    val cookingMinutes: Int? = null,
    val categories: List<String> = emptyList(),
    val visibility: String = "private",
    val sourceUrl: String? = null,
    val attribution: String? = null,
)

@Serializable
data class KitchenRecipeRef(
    val recipeId: Long,
    val version: Int,
    val visibility: String,
    val canonicalUrl: String,
)

@Serializable
data class KitchenRecipeDetails(
    val reference: KitchenRecipeRef,
    val recipe: RecipePayload,
)

@Serializable
data class RecipeRefreshResult(
    val draft: RecipeDraft,
    val currentRecipe: KitchenRecipeDetails,
)
