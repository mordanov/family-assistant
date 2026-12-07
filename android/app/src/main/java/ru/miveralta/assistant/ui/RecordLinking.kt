package ru.miveralta.assistant.ui

import java.util.UUID
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.Checkbox
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import java.util.Locale
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.DomainListUiState
import ru.miveralta.assistant.DomainLoadState
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.RecordRef
import ru.miveralta.assistant.api.model.RecordType

internal data class SourceCaptureState(
    val list: DomainListUiState<Capture>,
    val loadMore: () -> Unit,
    val retry: () -> Unit,
)

@Composable
internal fun rememberSourceCaptures(owner: UUID, viewModel: AppViewModel): SourceCaptureState {
    var list by remember(owner) { mutableStateOf(DomainListUiState<Capture>(owner = owner)) }
    val scope = rememberCoroutineScope()
    val failureText = stringResource(R.string.source_capture_load_failed)

    fun load(cursor: String?) {
        val loadingMore = cursor != null
        if (list.loadState == DomainLoadState.LOADING || list.loadingMore) return
        list = list.copy(
            loadState = if (loadingMore) list.loadState else DomainLoadState.LOADING,
            loadingMore = loadingMore,
            error = null,
        )
        scope.launch {
            try {
                val page = viewModel.captures.history(owner, cursor)
                list = list.copy(
                    items = if (loadingMore) {
                        (list.items + page.items).distinctBy(Capture::id)
                    } else {
                        page.items
                    },
                    nextCursor = page.nextCursor,
                    loadState = if (page.items.isEmpty() && list.items.isEmpty()) {
                        DomainLoadState.EMPTY
                    } else {
                        DomainLoadState.LOADED
                    },
                    loadingMore = false,
                    error = null,
                )
            } catch (error: CancellationException) {
                throw error
            } catch (_: Exception) {
                list = list.copy(
                    loadState = if (loadingMore) list.loadState else DomainLoadState.UNAVAILABLE,
                    loadingMore = false,
                    error = failureText,
                )
            }
        }
    }

    LaunchedEffect(owner) { load(null) }
    return SourceCaptureState(
        list = list,
        loadMore = { list.nextCursor?.let(::load) },
        retry = { load(null) },
    )
}

@Composable
internal fun CaptureLinksPicker(
    state: DomainListUiState<Capture>,
    existing: List<RecordRef>,
    selectedIds: Set<UUID>,
    onSelectionChange: (Set<UUID>) -> Unit,
    tagPrefix: String,
    onLoadMore: () -> Unit,
    onRetry: () -> Unit,
) {
    val fallbackFormat = stringResource(R.string.source_capture_title_with_id)
    val records = (existing + state.items.map { capture ->
        val title = (capture.original.text ?: capture.original.url ?: capture.transcript)
            ?.trim()
            ?.takeIf(String::isNotEmpty)
            ?.take(100)
            ?: String.format(Locale.getDefault(), fallbackFormat, capture.id.toString().take(8))
        RecordRef(RecordType.CAPTURE, capture.id, title)
    }).distinctBy(RecordRef::id)
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(stringResource(R.string.source_captures))
        if (state.loadState == DomainLoadState.LOADING) {
            Text(stringResource(R.string.domain_loading))
        } else if (state.loadState == DomainLoadState.UNAVAILABLE) {
            Text(stringResource(R.string.source_capture_load_failed))
            TextButton(onClick = onRetry) { Text(stringResource(R.string.domain_retry)) }
        } else if (records.isEmpty()) {
            Text(stringResource(R.string.source_capture_empty))
        }
        RecordLinksPicker(
            records = records,
            selectedIds = selectedIds,
            onSelectionChange = onSelectionChange,
            tagPrefix = tagPrefix,
        )
        if (state.nextCursor != null) {
            TextButton(onClick = onLoadMore, enabled = !state.loadingMore) {
                Text(stringResource(if (state.loadingMore) R.string.domain_loading else R.string.source_capture_load_more))
            }
        }
    }
}

@Composable
internal fun RecordLinksPicker(
    title: String? = null,
    records: List<RecordRef>,
    selectedIds: Set<UUID>,
    onSelectionChange: (Set<UUID>) -> Unit,
    tagPrefix: String,
) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        title?.let { Text(it) }
        records.forEach { record ->
            Row(
                Modifier.fillMaxWidth().toggleable(
                    value = record.id in selectedIds,
                    role = Role.Checkbox,
                    onValueChange = { checked ->
                        onSelectionChange(
                            if (checked) selectedIds + record.id else selectedIds - record.id,
                        )
                    },
                ).testTag("$tagPrefix-${record.id}"),
            ) {
                Checkbox(checked = record.id in selectedIds, onCheckedChange = null)
                Text(record.title)
            }
        }
    }
}
