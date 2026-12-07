package ru.miveralta.assistant.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.KitchenRecipeDetails
import ru.miveralta.assistant.api.model.RecipeIngredient

internal fun recipeFailureStatus(failureCode: String?): Int? = when (failureCode) {
    null -> null
    "version_conflict" -> R.string.recipe_version_conflict
    else -> R.string.recipe_not_saved
}

@Composable
internal fun RecipeFailureNotice(failureCode: String?) {
    recipeFailureStatus(failureCode)?.let { Text(stringResource(it)) }
}

@Composable
internal fun KitchenRecipeRefreshNotice(details: KitchenRecipeDetails) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(stringResource(R.string.recipe_refresh_success, details.reference.version))
        Text(stringResource(R.string.recipe_current_title, details.recipe.title))
        Text(stringResource(R.string.recipe_current_visibility, details.reference.visibility))
        details.recipe.description?.takeIf(String::isNotBlank)?.let {
            Text(stringResource(R.string.recipe_current_description, it))
        }
        Text(
            stringResource(
                R.string.recipe_current_ingredients,
                details.recipe.ingredients.joinToString("\n") { ingredient ->
                    listOfNotNull(ingredient.quantity, ingredient.unit, ingredient.name)
                        .joinToString(" ")
                },
            ),
        )
        Text(
            stringResource(
                R.string.recipe_current_instructions,
                details.recipe.instructions.joinToString("\n"),
            ),
        )
        details.recipe.preparationMinutes?.let {
            Text(stringResource(R.string.recipe_current_preparation, it))
        }
        details.recipe.cookingMinutes?.let {
            Text(stringResource(R.string.recipe_current_cooking, it))
        }
        details.recipe.categories.takeIf { it.isNotEmpty() }?.let {
            Text(stringResource(R.string.recipe_current_categories, it.joinToString(", ")))
        }
        details.recipe.attribution?.takeIf(String::isNotBlank)?.let {
            Text(stringResource(R.string.recipe_current_attribution, it))
        }
    }
}

@Composable
internal fun RecipeRefreshFailureNotice() {
    Text(stringResource(R.string.recipe_refresh_failed))
}

@Composable
internal fun RecipeStatusCard(
    owner: java.util.UUID,
    viewModel: AppViewModel,
    modifier: Modifier = Modifier,
    onReviewInInbox: () -> Unit,
) {
    val state by viewModel.recipes.collectAsState()
    val scope = rememberCoroutineScope()
    var query by remember { mutableStateOf("") }
    LaunchedEffect(owner) { viewModel.refreshRecipes(owner) }

    LazyColumn(
        modifier = modifier.fillMaxSize(),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        state.error?.let { error ->
            item { Text(stringResource(R.string.recipes_error, error)) }
        }
        item {
            Row(
                Modifier.fillMaxWidth().padding(horizontal = 16.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                OutlinedTextField(
                    value = query,
                    onValueChange = { query = it },
                    label = { Text(stringResource(R.string.recipes_search)) },
                    modifier = Modifier.weight(1f),
                )
                Button(onClick = { scope.launch { runCatching { viewModel.searchRecipes(owner, query) } } }) {
                    Text(stringResource(R.string.action_search))
                }
            }
        }
        items(state.results, key = { "recipe-${it.recipeId}" }) { recipe ->
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(recipe.canonicalUrl)
                    Text(stringResource(R.string.recipe_version_status, recipe.version, recipe.visibility))
                }
            }
        }
        item { Text(stringResource(R.string.recipes_drafts), Modifier.padding(horizontal = 16.dp)) }
        items(state.drafts, key = { it.id }) { draft ->
            val savedReference = draft.partnerRecipeId != null && draft.partnerVersion != null
            val requiresKitchenRefresh = draft.failureCode == "version_conflict"
            val editable = draft.status == "draft" ||
                (savedReference && (draft.status == "saved" ||
                    (draft.status == "not_saved" && !requiresKitchenRefresh)))
            var title by remember(draft.id, draft.recipe.title) { mutableStateOf(draft.recipe.title) }
            var ingredients by remember(draft.id, draft.recipe.ingredients) {
                mutableStateOf(draft.recipe.ingredients.joinToString("\n") { it.name })
            }
            var instructions by remember(draft.id, draft.recipe.instructions) {
                mutableStateOf(draft.recipe.instructions.joinToString("\n"))
            }
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(stringResource(R.string.recipe_status, draft.status))
                    if (draft.partnerCanonicalUrl != null) Text(draft.partnerCanonicalUrl)
                    if (savedReference && draft.status == "saved") {
                        val recipeId = draft.partnerRecipeId
                        val version = draft.partnerVersion
                        if (recipeId != null && version != null) {
                            Text(stringResource(R.string.recipe_edit_saved, recipeId, version))
                        }
                    }
                    RecipeFailureNotice(draft.failureCode)
                    state.currentKitchenRecipes[draft.id]?.takeIf {
                        draft.status == "draft" && it.reference.version == draft.partnerVersion
                    }?.let { current ->
                        KitchenRecipeRefreshNotice(current)
                    }
                    if (draft.id in state.refreshFailedDrafts) {
                        RecipeRefreshFailureNotice()
                    }
                    if (editable) {
                        OutlinedTextField(
                            value = title,
                            onValueChange = { title = it },
                            label = { Text(stringResource(R.string.recipe_title)) },
                        )
                        OutlinedTextField(
                            value = ingredients,
                            onValueChange = { ingredients = it },
                            label = { Text(stringResource(R.string.recipe_ingredients)) },
                        )
                        OutlinedTextField(
                            value = instructions,
                            onValueChange = { instructions = it },
                            label = { Text(stringResource(R.string.recipe_instructions)) },
                        )
                        Button(onClick = {
                            val payload = draft.recipe.copy(
                                title = title.trim(),
                                ingredients = if (
                                    ingredients == draft.recipe.ingredients.joinToString("\n") { it.name }
                                ) {
                                    draft.recipe.ingredients
                                } else {
                                    ingredients.lines().filter(String::isNotBlank).map {
                                        RecipeIngredient(name = it.trim())
                                    }
                                },
                                instructions = instructions.lines().filter(String::isNotBlank),
                            )
                            scope.launch {
                                runCatching { viewModel.updateRecipeDraft(owner, draft.id, payload) }
                            }
                        }) {
                            Text(
                                stringResource(
                                    if (savedReference) {
                                        R.string.recipe_stage_edit
                                    } else {
                                        R.string.action_save
                                    },
                                ),
                            )
                        }
                    }
                    if (draft.status == "draft" && draft.missingFields.isEmpty()) {
                        Button(onClick = {
                            scope.launch {
                                runCatching { viewModel.confirmRecipeDraft(owner, draft.id) }
                                    .onSuccess { onReviewInInbox() }
                            }
                        }) {
                            Text(
                                stringResource(
                                    if (savedReference) {
                                        R.string.recipe_review_edit
                                    } else {
                                        R.string.recipe_review_and_confirm
                                    },
                                ),
                            )
                        }
                    }
                    if (draft.status == "not_saved") {
                        if (requiresKitchenRefresh && savedReference) {
                            Button(
                                enabled = draft.id !in state.refreshingDrafts,
                                onClick = {
                                    scope.launch {
                                        runCatching { viewModel.refreshRecipeDraft(owner, draft.id) }
                                    }
                                },
                            ) {
                                Text(
                                    stringResource(
                                        if (draft.id in state.refreshingDrafts) {
                                            R.string.recipe_refreshing_current
                                        } else {
                                            R.string.recipe_refresh_current
                                        },
                                    ),
                                )
                            }
                        } else OutlinedButton(onClick = {
                            scope.launch { runCatching { viewModel.retryRecipeDraft(owner, draft.id) } }
                        }) {
                            Text(
                                stringResource(
                                    if (savedReference) {
                                        R.string.recipe_retry_edit
                                    } else {
                                        R.string.recipe_retry
                                    },
                                ),
                            )
                        }
                    }
                    if (draft.status == "saved" && draft.partnerRecipeId != null) {
                        Text(stringResource(R.string.recipe_saved_reference, draft.partnerRecipeId))
                    }
                }
            }
        }
    }
}
