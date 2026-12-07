package ru.miveralta.assistant.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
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
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.InboxUiState
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.RelationshipDecision
import ru.miveralta.assistant.api.model.RelationshipStatus
import ru.miveralta.assistant.api.model.RelationshipSuggestion

@Composable
internal fun InboxScreen(owner: UUID, viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val state by viewModel.inbox.collectAsState()
    LaunchedEffect(owner) { viewModel.refreshInbox(owner) }

    LazyColumn(
        modifier = modifier.fillMaxSize().padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            TextButton(
                enabled = !state.loading,
                onClick = { viewModel.refreshInbox(owner) },
            ) { Text(stringResource(R.string.inbox_refresh)) }
            if (state.loading) Text(stringResource(R.string.inbox_loading))
            if (state.unavailable) {
                Column {
                    Text(stringResource(R.string.inbox_unavailable))
                    TextButton(onClick = { viewModel.refreshInbox(owner) }) {
                        Text(stringResource(R.string.chat_retry))
                    }
                }
            }
            if (!state.loading && !state.unavailable &&
                state.interactions.isEmpty() && state.relationships.isEmpty()
            ) {
                Text(stringResource(R.string.inbox_empty))
            }
        }
        items(state.interactions, key = { "interaction-${it.id}" }) { interaction ->
            InteractionCard(interaction) { request, idempotencyKey ->
                viewModel.resolveInteraction(owner, interaction.id, idempotencyKey, request)
            }
        }
        items(state.relationships, key = { "relationship-${it.id}" }) { suggestion ->
            RelationshipSuggestionCard(suggestion) { decision ->
                viewModel.resolveRelationship(owner, suggestion.id, decision)
            }
        }
        if (state.nextRelationshipsCursor != null) {
            item {
                InboxLoadMoreRelationships(state) { viewModel.loadMoreRelationships(owner) }
            }
        }
    }
}

@Composable
internal fun InboxLoadMoreRelationships(state: InboxUiState, onLoadMore: () -> Unit) {
    if (state.nextRelationshipsCursor == null) return
    TextButton(
        enabled = !state.loadingMoreRelationships,
        onClick = onLoadMore,
    ) {
        Text(
            stringResource(
                if (state.loadingMoreRelationships) R.string.inbox_loading_more
                else R.string.inbox_load_more
            )
        )
    }
}

@Composable
internal fun RelationshipSuggestionCard(
    suggestion: RelationshipSuggestion,
    onResolve: suspend (RelationshipDecision) -> Unit,
) {
    val scope = rememberCoroutineScope()
    var resolving by remember(suggestion.id) { mutableStateOf(false) }
    var reviewedStatus by remember(suggestion.id) { mutableStateOf<RelationshipStatus?>(null) }
    var error by remember(suggestion.id) { mutableStateOf(false) }

    fun resolve(decision: RelationshipDecision) {
        if (resolving) return
        resolving = true
        error = false
        scope.launch {
            try {
                onResolve(decision)
                reviewedStatus = if (decision == RelationshipDecision.ACCEPT) {
                    RelationshipStatus.ACCEPTED
                } else {
                    RelationshipStatus.REJECTED
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                error = true
            } finally {
                resolving = false
            }
        }
    }

    Surface(
        color = MaterialTheme.colorScheme.surfaceVariant,
        shape = MaterialTheme.shapes.medium,
    ) {
        Column(
            Modifier.fillMaxWidth().padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Text(
                stringResource(
                    R.string.relationship_summary,
                    suggestion.source.title,
                    suggestion.target.title,
                ),
                style = MaterialTheme.typography.titleSmall,
            )
            Text(suggestion.rationale)
            Text(
                stringResource(
                    R.string.relationship_confidence,
                    (suggestion.confidence * 100).toInt(),
                ),
                style = MaterialTheme.typography.labelMedium,
            )
            if (suggestion.status == RelationshipStatus.PENDING && reviewedStatus == null) {
                RowActions(
                    enabled = !resolving,
                    onAccept = {
                        resolve(RelationshipDecision.ACCEPT)
                    },
                    onReject = {
                        resolve(RelationshipDecision.REJECT)
                    },
                )
            } else {
                Text(stringResource(R.string.relationship_reviewed))
            }
            if (resolving) Text(stringResource(R.string.interaction_sending))
            if (error) Text(stringResource(R.string.relationship_failed))
            HorizontalDivider()
        }
    }
}

@Composable
private fun RowActions(enabled: Boolean, onAccept: () -> Unit, onReject: () -> Unit) {
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button(enabled = enabled, onClick = onAccept) { Text(stringResource(R.string.relationship_accept)) }
        TextButton(enabled = enabled, onClick = onReject) {
            Text(stringResource(R.string.relationship_reject))
        }
    }
}
