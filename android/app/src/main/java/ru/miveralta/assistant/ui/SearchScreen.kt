package ru.miveralta.assistant.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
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
import androidx.compose.ui.unit.dp
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.SearchHit

@Composable
internal fun SearchScreen(owner: UUID, viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val state by viewModel.search.collectAsState()
    val scope = rememberCoroutineScope()
    var query by remember { mutableStateOf("") }
    var selected by remember { mutableStateOf<Capture?>(null) }
    var opening by remember { mutableStateOf(false) }
    var captureUnavailable by remember { mutableStateOf(false) }

    Column(modifier.fillMaxSize().padding(horizontal = 16.dp)) {
        OutlinedTextField(
            value = query,
            onValueChange = { query = it },
            label = { Text(stringResource(R.string.search_input)) },
            modifier = Modifier.fillMaxWidth().testTag("search-input"),
        )
        Button(
            enabled = query.isNotBlank() && !state.loading,
            onClick = { viewModel.search(owner, query) },
            modifier = Modifier.padding(vertical = 8.dp),
        ) { Text(stringResource(R.string.search_submit)) }
        when {
            state.loading -> Text(stringResource(R.string.search_loading))
            state.unavailable -> {
                Text(stringResource(R.string.search_unavailable))
                TextButton(onClick = { viewModel.search(owner, query) }) {
                    Text(stringResource(R.string.search_retry))
                }
            }
            state.query.isNotBlank() && state.results.isEmpty() ->
                Text(stringResource(R.string.search_empty))
        }
        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            items(state.results, key = { it.captureId }) { hit ->
                SearchResultCard(hit) {
                    opening = true
                    captureUnavailable = false
                    scope.launch {
                        try {
                            selected = viewModel.getCapture(owner, hit.captureId)
                        } catch (e: CancellationException) {
                            throw e
                        } catch (_: Exception) {
                            captureUnavailable = true
                        } finally {
                            opening = false
                        }
                    }
                }
            }
            if (state.nextCursor != null) item {
                TextButton(
                    enabled = !state.loading,
                    onClick = { viewModel.search(owner, state.query, state.nextCursor) },
                ) { Text(stringResource(R.string.search_more)) }
            }
        }
        if (opening) Text(stringResource(R.string.search_opening))
        if (captureUnavailable) Text(stringResource(R.string.search_capture_unavailable))
    }

    selected?.let { capture ->
        AlertDialog(
            onDismissRequest = { selected = null },
            title = {
                Text(
                    capture.original.text ?: capture.original.url ?: stringResource(capture.source.label()),
                )
            },
            text = {
                Text(capture.transcript ?: capture.original.text ?: capture.original.url.orEmpty())
            },
            confirmButton = {
                TextButton(onClick = { selected = null }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
}

private fun ru.miveralta.assistant.api.model.CaptureSource.label() = when (this) {
    ru.miveralta.assistant.api.model.CaptureSource.CHAT_TEXT,
    ru.miveralta.assistant.api.model.CaptureSource.SHARE_TEXT -> R.string.capture_note
    ru.miveralta.assistant.api.model.CaptureSource.CHAT_VOICE -> R.string.capture_audio
    ru.miveralta.assistant.api.model.CaptureSource.SHARE_URL -> R.string.capture_link
    ru.miveralta.assistant.api.model.CaptureSource.SHARE_FILE -> R.string.capture_files
}

@Composable
internal fun SearchResultCard(hit: SearchHit, onOpen: (SearchHit) -> Unit) {
    Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
        TextButton(onClick = { onOpen(hit) }) {
            Text(hit.title, modifier = Modifier.fillMaxWidth())
        }
        Text(hit.snippet, Modifier.padding(horizontal = 12.dp))
        if (hit.related.isNotEmpty()) {
            Text(
                stringResource(R.string.search_related, hit.related.joinToString { it.title }),
                Modifier.padding(horizontal = 12.dp),
            )
        }
    }
}
