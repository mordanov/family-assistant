package ru.miveralta.assistant.ui

import android.icu.lang.UCharacter
import java.text.Normalizer
import java.util.UUID
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.DomainLoadState
import ru.miveralta.assistant.R
import ru.miveralta.assistant.ShoppingUiState
import ru.miveralta.assistant.api.ApiException
import ru.miveralta.assistant.api.model.ShoppingItem
import ru.miveralta.assistant.api.model.ShoppingItemCreate
import ru.miveralta.assistant.api.model.ShoppingItemPatch
import ru.miveralta.assistant.api.model.ShoppingStatus
import ru.miveralta.assistant.api.model.UnitConflictChoice

@Composable
internal fun ShoppingScreen(owner: UUID, viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val state by viewModel.domainState.shopping.collectAsState()
    LaunchedEffect(owner) { viewModel.domainState.refreshShopping(owner) }
    ShoppingScreenContent(
        state = state,
        onRetry = { viewModel.domainState.refreshShopping(owner) },
        onLoadMore = { viewModel.domainState.loadMoreShopping(owner) },
        onAdd = { key, body -> viewModel.domainState.addShoppingItem(owner, key, body) },
        onUpdate = { item, body -> viewModel.domainState.updateShoppingItem(owner, item.id, body) },
        onPurchase = { item -> viewModel.domainState.purchaseShoppingItem(owner, item.id) },
        onUndo = { item -> viewModel.domainState.undoShoppingPurchase(owner, item.id) },
        onRemove = { item -> viewModel.domainState.removeShoppingItem(owner, item.id) },
        modifier = modifier,
    )
}

private fun normalizedShoppingName(name: String): String =
    UCharacter.foldCase(
        Normalizer.normalize(name, Normalizer.Form.NFKC),
        true,
    )
        .trim { it.isWhitespace() }
        .split(Regex("(?U)\\s+"))
        .filter(String::isNotEmpty)
        .joinToString(" ")

@Composable
internal fun ShoppingScreenContent(
    state: ShoppingUiState,
    onRetry: () -> Unit,
    onLoadMore: () -> Unit = {},
    onAdd: suspend (UUID, ShoppingItemCreate) -> Unit,
    onUpdate: suspend (ShoppingItem, ShoppingItemPatch) -> Unit,
    onPurchase: suspend (ShoppingItem) -> Unit,
    onUndo: suspend (ShoppingItem) -> Unit,
    onRemove: suspend (ShoppingItem) -> Unit,
    modifier: Modifier = Modifier,
) {
    val scope = rememberCoroutineScope()
    var editing by remember { mutableStateOf<ShoppingItem?>(null) }
    var showingForm by remember { mutableStateOf(false) }
    var removing by remember { mutableStateOf<ShoppingItem?>(null) }
    var name by remember { mutableStateOf("") }
    var quantity by remember { mutableStateOf("1") }
    var unit by remember { mutableStateOf("") }
    var category by remember { mutableStateOf("") }
    var unitConflict by remember { mutableStateOf(false) }
    var conflictChoice by remember { mutableStateOf<UnitConflictChoice?>(null) }
    var existingItemId by remember { mutableStateOf<UUID?>(null) }
    val createKey = remember(name, quantity, unit, category, conflictChoice, existingItemId) {
        UUID.randomUUID()
    }

    Column(
        modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        when (state.loadState) {
            DomainLoadState.EMPTY -> Text(stringResource(R.string.shopping_empty))
            DomainLoadState.LOADING -> {
                val label = stringResource(R.string.domain_loading)
                androidx.compose.material3.CircularProgressIndicator(
                    modifier = Modifier.padding(8.dp).semantics { contentDescription = label },
                    strokeWidth = 3.dp,
                )
            }
            DomainLoadState.UNAVAILABLE -> Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(stringResource(R.string.domain_unavailable))
                if (!unitConflict && state.error != null) DomainActionError()
                TextButton(onClick = onRetry) { Text(stringResource(R.string.domain_retry)) }
            }
            DomainLoadState.LOADED -> if (state.error != null) DomainActionError()
        }
        if (state.loadState != DomainLoadState.LOADING &&
            state.loadState != DomainLoadState.UNAVAILABLE
        ) {
            Button(onClick = {
                editing = null
                name = ""
                quantity = "1"
                unit = ""
                category = ""
                unitConflict = false
                conflictChoice = null
                existingItemId = null
                showingForm = true
            }) { Text(stringResource(R.string.shopping_add)) }
        }
        state.list?.items.orEmpty().filter { it.status != ShoppingStatus.REMOVED }.forEach { item ->
            Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                Text(item.name, style = MaterialTheme.typography.titleMedium)
                Text(
                    stringResource(
                        R.string.shopping_item_details,
                        item.quantity,
                        item.unit ?: stringResource(R.string.shopping_no_unit),
                        item.category ?: stringResource(R.string.shopping_no_category),
                    ),
                )
                Text(stringResource(shoppingStatusLabel(item.status)))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (item.status == ShoppingStatus.ACTIVE) {
                        OutlinedButton(onClick = {
                            editing = item
                            name = item.name
                            quantity = item.quantity
                            unit = item.unit.orEmpty()
                            category = item.category.orEmpty()
                            unitConflict = false
                            conflictChoice = null
                            existingItemId = null
                            showingForm = true
                        }) { Text(stringResource(R.string.shopping_edit)) }
                        TextButton(onClick = {
                            scope.launch {
                                runScreenMutation {
                                    onPurchase(item)
                                }
                            }
                        }) {
                            Text(stringResource(R.string.shopping_mark_purchased))
                        }
                        TextButton(onClick = { removing = item }) {
                            Text(stringResource(R.string.shopping_remove))
                        }
                    } else if (item.status == ShoppingStatus.PURCHASED) {
                        TextButton(onClick = {
                            scope.launch {
                                runScreenMutation {
                                    onUndo(item)
                                }
                            }
                        }) {
                            Text(stringResource(R.string.shopping_undo_purchase))
                        }
                    }
                }
                if (state.list?.nextCursor != null) {
                    TextButton(onClick = onLoadMore, enabled = !state.loadingMore) {
                        Text(
                            stringResource(
                                if (state.loadingMore) R.string.shopping_loading_more
                                else R.string.shopping_load_more,
                            ),
                        )
                    }
                }
            }
        }
    }

    if (showingForm) {
        AlertDialog(
            onDismissRequest = {
                showingForm = false
                unitConflict = false
            },
            title = { Text(stringResource(if (editing == null) R.string.shopping_add else R.string.shopping_edit)) },
            text = {
                Column(
                    Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (!unitConflict && state.error != null) DomainActionError()
                    OutlinedTextField(
                        value = name,
                        onValueChange = {
                            name = it
                            unitConflict = false
                            conflictChoice = null
                            existingItemId = null
                        },
                        label = { Text(stringResource(R.string.shopping_name)) },
                        modifier = Modifier.fillMaxWidth().testTag("shopping-name"),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = quantity,
                        onValueChange = {
                            quantity = it
                            unitConflict = false
                            conflictChoice = null
                            existingItemId = null
                        },
                        label = { Text(stringResource(R.string.shopping_quantity)) },
                        modifier = Modifier.fillMaxWidth().testTag("shopping-quantity"),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = unit,
                        onValueChange = {
                            unit = it
                            unitConflict = false
                            conflictChoice = null
                            existingItemId = null
                        },
                        label = { Text(stringResource(R.string.shopping_unit)) },
                        modifier = Modifier.fillMaxWidth().testTag("shopping-unit"),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = category,
                        onValueChange = {
                            category = it
                            unitConflict = false
                            conflictChoice = null
                            existingItemId = null
                        },
                        label = { Text(stringResource(R.string.shopping_category)) },
                        modifier = Modifier.fillMaxWidth().testTag("shopping-category"),
                        singleLine = true,
                    )
                    if (unitConflict) {
                        Text(stringResource(R.string.shopping_unit_conflict))
                        state.list?.items.orEmpty()
                            .filter {
                                it.status == ShoppingStatus.ACTIVE &&
                                    normalizedShoppingName(it.name) == normalizedShoppingName(name)
                            }
                            .forEach { existing ->
                                TextButton(onClick = {
                                    conflictChoice = UnitConflictChoice.USE_EXISTING_UNIT
                                    existingItemId = existing.id
                                }) {
                                    Text(
                                        stringResource(
                                            R.string.shopping_use_existing_unit,
                                            existing.name,
                                            existing.unit ?: stringResource(R.string.shopping_no_unit),
                                        ),
                                    )
                                }
                            }
                        TextButton(onClick = {
                            conflictChoice = UnitConflictChoice.KEEP_SEPARATE
                            existingItemId = null
                        }) { Text(stringResource(R.string.shopping_keep_separate)) }
                    }
                }
            },
            confirmButton = {
                TextButton(
                    enabled = name.isNotBlank() && quantity.isNotBlank(),
                    onClick = {
                        val current = editing
                        if (current != null) {
                            scope.launch {
                                if (runScreenMutation {
                                    onUpdate(
                                        current,
                                        ShoppingItemPatch(
                                            name = name.trim(),
                                            quantity = quantity.trim(),
                                            unit = unit.trim().ifEmpty { null },
                                            category = category.trim().ifEmpty { null },
                                        ),
                                    )
                                }) {
                                    showingForm = false
                                }
                            }
                        } else {
                            val body = ShoppingItemCreate(
                                name = name.trim(),
                                quantity = quantity.trim(),
                                unit = unit.trim().ifEmpty { null },
                                category = category.trim().ifEmpty { null },
                                unitConflictChoice = conflictChoice,
                                existingItemId = existingItemId,
                            )
                            scope.launch {
                                try {
                                    onAdd(createKey, body)
                                    showingForm = false
                                    unitConflict = false
                                } catch (error: CancellationException) {
                                    throw error
                                } catch (error: Exception) {
                                    if ((error as? ApiException)?.code == "SHOPPING_UNIT_CONFLICT") {
                                        unitConflict = true
                                    }
                                }
                            }
                        }
                    },
                ) { Text(stringResource(R.string.shopping_save)) }
            },
            dismissButton = {
                TextButton(onClick = { showingForm = false }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
    removing?.let { item ->
        AlertDialog(
            onDismissRequest = { removing = null },
            title = { Text(stringResource(R.string.shopping_remove_title)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(stringResource(R.string.shopping_remove_body, item.name))
                    if (state.error != null) DomainActionError()
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    scope.launch {
                        if (runScreenMutation { onRemove(item) }) {
                            removing = null
                        }
                    }
                }) {
                    Text(stringResource(R.string.shopping_confirm_remove))
                }
            },
            dismissButton = {
                TextButton(onClick = { removing = null }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
}

private fun shoppingStatusLabel(status: ShoppingStatus) = when (status) {
    ShoppingStatus.ACTIVE -> R.string.shopping_status_active
    ShoppingStatus.PURCHASED -> R.string.shopping_status_purchased
    ShoppingStatus.REMOVED -> R.string.shopping_status_removed
}
