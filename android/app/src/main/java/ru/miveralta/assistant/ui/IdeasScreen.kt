package ru.miveralta.assistant.ui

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
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.OutlinedTextField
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
import ru.miveralta.assistant.DomainListUiState
import ru.miveralta.assistant.DomainLoadState
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.Idea
import ru.miveralta.assistant.api.model.IdeaCreate
import ru.miveralta.assistant.api.model.IdeaPatch
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.RecordRef
import ru.miveralta.assistant.api.model.RecordType
import ru.miveralta.assistant.api.model.Task
import ru.miveralta.assistant.api.model.Trip
import ru.miveralta.assistant.api.model.Visibility

@Composable
internal fun IdeasScreen(owner: UUID, viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val state by viewModel.domainState.ideas.collectAsState()
    val trips by viewModel.domainState.trips.collectAsState()
    val tasks by viewModel.domainState.tasks.collectAsState()
    val sourceCaptures = rememberSourceCaptures(owner, viewModel)
    var query by remember { mutableStateOf("") }
    LaunchedEffect(owner, query) {
        viewModel.domainState.refreshIdeas(owner, query = query)
    }
    LaunchedEffect(owner) {
        viewModel.domainState.refreshTrips(owner, query = null)
        viewModel.domainState.refreshTasks(owner)
    }
    IdeasScreenContent(
        state = state,
        trips = trips,
        tasks = tasks,
        sourceCaptures = sourceCaptures.list,
        query = query,
        onQueryChange = { query = it },
        onRetry = {
            viewModel.domainState.refreshIdeas(owner, query = query)
            viewModel.domainState.refreshTrips(owner, query = null)
            viewModel.domainState.refreshTasks(owner)
        },
        onCreate = { key, body -> viewModel.domainState.createIdea(owner, key, body) },
        onUpdate = { idea, body -> viewModel.domainState.updateIdea(owner, idea.id, body) },
        onArchive = { idea -> viewModel.domainState.archiveIdea(owner, idea.id) },
        onLoadMore = { viewModel.domainState.loadMoreIdeas(owner) },
        onLoadMoreTrips = { viewModel.domainState.loadMoreTrips(owner) },
        onLoadMoreTasks = { viewModel.domainState.loadMoreTasks(owner) },
        onLoadMoreSourceCaptures = sourceCaptures.loadMore,
        onRetrySourceCaptures = sourceCaptures.retry,
        modifier = modifier,
    )
}

@Composable
internal fun IdeasScreenContent(
    state: DomainListUiState<Idea>,
    trips: DomainListUiState<Trip> = DomainListUiState(),
    tasks: DomainListUiState<Task> = DomainListUiState(),
    sourceCaptures: DomainListUiState<Capture> = DomainListUiState(),
    query: String = "",
    onQueryChange: (String) -> Unit = {},
    onRetry: () -> Unit,
    onCreate: suspend (UUID, IdeaCreate) -> Unit,
    onUpdate: suspend (Idea, IdeaPatch) -> Unit,
    onArchive: suspend (Idea) -> Unit,
    onLoadMore: () -> Unit = {},
    onLoadMoreTrips: () -> Unit = {},
    onLoadMoreTasks: () -> Unit = {},
    onLoadMoreSourceCaptures: () -> Unit = {},
    onRetrySourceCaptures: () -> Unit = {},
    modifier: Modifier = Modifier,
) {
    var editing by remember { mutableStateOf<Idea?>(null) }
    var showingForm by remember { mutableStateOf(false) }
    var archiving by remember { mutableStateOf<Idea?>(null) }
    var title by remember { mutableStateOf("") }
    var description by remember { mutableStateOf("") }
    var tagsText by remember { mutableStateOf("") }
    var sourceCaptureIds by remember { mutableStateOf(setOf<UUID>()) }
    var tripIds by remember { mutableStateOf(setOf<UUID>()) }
    var taskIds by remember { mutableStateOf(setOf<UUID>()) }
    var visibility by remember { mutableStateOf(Visibility.FAMILY) }
    val scope = rememberCoroutineScope()
    val tags = tagsText.split(',').map(String::trim).filter(String::isNotEmpty)
    val createKey = remember(title, description, visibility, tags, sourceCaptureIds, tripIds, taskIds) {
        UUID.randomUUID()
    }

    Column(
        modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        DomainLoadPanel(state.loadState, state.error, R.string.idea_empty, onRetry)
        OutlinedTextField(
            value = query,
            onValueChange = onQueryChange,
            label = { Text(stringResource(R.string.idea_search)) },
            modifier = Modifier.fillMaxWidth().testTag("idea-search"),
            singleLine = true,
        )
        if (state.loadState != DomainLoadState.LOADING &&
            state.loadState != DomainLoadState.UNAVAILABLE
        ) {
            Button(onClick = {
                editing = null
                title = ""
                description = ""
                tagsText = ""
                sourceCaptureIds = emptySet()
                tripIds = emptySet()
                taskIds = emptySet()
                visibility = Visibility.FAMILY
                showingForm = true
            }) { Text(stringResource(R.string.idea_add)) }
        }
        state.items.forEach { idea ->
            Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                Text(idea.title, style = MaterialTheme.typography.titleMedium)
                idea.description?.takeIf(String::isNotBlank)?.let { Text(it) }
                Text(
                    stringResource(
                        R.string.idea_visibility_value,
                        stringResource(visibilityLabel(idea.visibility)),
                    ),
                )
                if (idea.tags.isNotEmpty()) {
                    Text(stringResource(R.string.idea_tags_value, idea.tags.joinToString()))
                }
                val references = (idea.trips + idea.tasks + idea.sourceCaptures)
                    .map { it.title }.filter(String::isNotBlank)
                if (references.isNotEmpty()) {
                    Text(stringResource(R.string.idea_linked_value, references.joinToString()))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = {
                        editing = idea
                        title = idea.title
                        description = idea.description.orEmpty()
                        tagsText = idea.tags.joinToString()
                        sourceCaptureIds = idea.sourceCaptures.map { it.id }.toSet()
                        tripIds = idea.trips.map { it.id }.toSet()
                        taskIds = idea.tasks.map { it.id }.toSet()
                        visibility = idea.visibility
                        showingForm = true
                    }) { Text(stringResource(R.string.idea_edit)) }
                    TextButton(onClick = { archiving = idea }) {
                        Text(stringResource(R.string.idea_archive))
                    }
                }
            }
        }
        DomainLoadMore(state, onLoadMore)
    }

    if (showingForm) {
        AlertDialog(
            onDismissRequest = { showingForm = false },
            title = { Text(stringResource(if (editing == null) R.string.idea_add else R.string.idea_edit)) },
            text = {
                Column(
                    Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (state.error != null) DomainActionError()
                    OutlinedTextField(
                        value = title,
                        onValueChange = { title = it },
                        label = { Text(stringResource(R.string.idea_title)) },
                        modifier = Modifier.fillMaxWidth().testTag("idea-title"),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = description,
                        onValueChange = { description = it },
                        label = { Text(stringResource(R.string.idea_description)) },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = tagsText,
                        onValueChange = { tagsText = it },
                        label = { Text(stringResource(R.string.idea_tags)) },
                        modifier = Modifier.fillMaxWidth(),
                        supportingText = { Text(stringResource(R.string.idea_tags_hint)) },
                    )
                    VisibilityPicker(visibility) { visibility = it }
                    CaptureLinksPicker(
                        state = sourceCaptures,
                        existing = editing?.sourceCaptures.orEmpty(),
                        selectedIds = sourceCaptureIds,
                        onSelectionChange = { sourceCaptureIds = it },
                        tagPrefix = "idea-source-capture",
                        onLoadMore = onLoadMoreSourceCaptures,
                        onRetry = onRetrySourceCaptures,
                    )
                    if (trips.loadState == DomainLoadState.LOADING) {
                        Text(stringResource(R.string.idea_trips_loading))
                    } else if (trips.loadState == DomainLoadState.UNAVAILABLE) {
                        Text(stringResource(R.string.idea_links_unavailable))
                    }
                    RecordLinksPicker(
                        title = stringResource(R.string.idea_linked_trips),
                        records = (editing?.trips.orEmpty() + trips.items.map {
                            RecordRef(RecordType.TRIP, it.id, it.destination)
                        }).distinctBy(RecordRef::id),
                        selectedIds = tripIds,
                        onSelectionChange = { tripIds = it },
                        tagPrefix = "idea-trip",
                    )
                    DomainLoadMore(trips, onLoadMoreTrips)
                    if (tasks.loadState == DomainLoadState.LOADING) {
                        Text(stringResource(R.string.idea_tasks_loading))
                    } else if (tasks.loadState == DomainLoadState.UNAVAILABLE) {
                        Text(stringResource(R.string.idea_links_unavailable))
                    }
                    RecordLinksPicker(
                        title = stringResource(R.string.idea_linked_tasks),
                        records = (editing?.tasks.orEmpty() + tasks.items.map {
                            RecordRef(RecordType.TASK, it.id, it.title)
                        }).distinctBy(RecordRef::id),
                        selectedIds = taskIds,
                        onSelectionChange = { taskIds = it },
                        tagPrefix = "idea-task",
                    )
                    DomainLoadMore(tasks, onLoadMoreTasks)
                }
            },
            confirmButton = {
                TextButton(
                    enabled = title.isNotBlank(),
                    onClick = {
                        val current = editing
                        scope.launch {
                            if (runScreenMutation {
                                if (current == null) {
                                    onCreate(
                                        createKey,
                                        IdeaCreate(
                                            title.trim(),
                                            description.trim().ifEmpty { null },
                                            visibility,
                                            tags,
                                            sourceCaptureIds = sourceCaptureIds.toList(),
                                            tripIds = tripIds.toList(),
                                            taskIds = taskIds.toList(),
                                        ),
                                    )
                                } else {
                                    onUpdate(
                                        current,
                                        IdeaPatch(
                                            title = title.trim(),
                                            description = description.trim(),
                                            visibility = visibility,
                                            tags = tags,
                                            sourceCaptureIds = sourceCaptureIds.toList(),
                                            tripIds = tripIds.toList(),
                                            taskIds = taskIds.toList(),
                                        ),
                                    )
                                }
                            }) {
                                showingForm = false
                            }
                        }
                    },
                ) { Text(stringResource(R.string.idea_save)) }
            },
            dismissButton = {
                TextButton(onClick = { showingForm = false }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
    archiving?.let { idea ->
        AlertDialog(
            onDismissRequest = { archiving = null },
            title = { Text(stringResource(R.string.idea_archive_title)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(stringResource(R.string.idea_archive_body, idea.title))
                    if (state.error != null) DomainActionError()
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    scope.launch {
                        if (runScreenMutation { onArchive(idea) }) {
                            archiving = null
                        }
                    }
                }) {
                    Text(stringResource(R.string.idea_archive_confirm))
                }
            },
            dismissButton = {
                TextButton(onClick = { archiving = null }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
}

@Composable
internal fun DomainLoadPanel(
    loadState: DomainLoadState,
    error: String?,
    emptyMessage: Int,
    onRetry: () -> Unit,
) {
    when (loadState) {
        DomainLoadState.EMPTY -> Text(stringResource(emptyMessage))
        DomainLoadState.LOADING -> {
            val label = stringResource(R.string.domain_loading)
            CircularProgressIndicator(
                modifier = Modifier.padding(8.dp).semantics { contentDescription = label },
                strokeWidth = 3.dp,
            )
        }
        DomainLoadState.UNAVAILABLE -> Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(stringResource(R.string.domain_unavailable))
            TextButton(onClick = onRetry) { Text(stringResource(R.string.domain_retry)) }
        }
        DomainLoadState.LOADED -> if (error != null) DomainActionError()
    }
}

@Composable
internal fun DomainLoadMore(state: DomainListUiState<*>, onLoadMore: () -> Unit) {
    if (state.nextCursor != null) {
        OutlinedButton(onClick = onLoadMore, enabled = !state.loadingMore) {
            Text(
                stringResource(
                    if (state.loadingMore) R.string.domain_loading else R.string.domain_load_more,
                ),
            )
        }
    }
}

@Composable
internal fun DomainActionError() =
    Text(stringResource(R.string.domain_action_failed), color = MaterialTheme.colorScheme.error)

@Composable
internal fun VisibilityPicker(value: Visibility, onChange: (Visibility) -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(stringResource(R.string.domain_visibility))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(
                selected = value == Visibility.FAMILY,
                onClick = { onChange(Visibility.FAMILY) },
                label = { Text(stringResource(R.string.domain_family)) },
            )
            FilterChip(
                selected = value == Visibility.PRIVATE,
                onClick = { onChange(Visibility.PRIVATE) },
                label = { Text(stringResource(R.string.domain_private)) },
            )
        }
    }
}

internal fun visibilityLabel(visibility: Visibility) =
    if (visibility == Visibility.FAMILY) R.string.domain_family else R.string.domain_private

internal suspend fun runScreenMutation(action: suspend () -> Unit): Boolean =
    try {
        action()
        true
    } catch (error: CancellationException) {
        throw error
    } catch (_: Exception) {
        false
    }
