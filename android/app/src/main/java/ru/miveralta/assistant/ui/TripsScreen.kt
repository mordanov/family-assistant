package ru.miveralta.assistant.ui

import java.util.UUID
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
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
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.DomainListUiState
import ru.miveralta.assistant.DomainLoadState
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.FamilyMember
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.Idea
import ru.miveralta.assistant.api.model.PreparationItemCreate
import ru.miveralta.assistant.api.model.PreparationItemPatch
import ru.miveralta.assistant.api.model.PreparationStatus
import ru.miveralta.assistant.api.model.Trip
import ru.miveralta.assistant.api.model.TripCreate
import ru.miveralta.assistant.api.model.TripDateChange
import ru.miveralta.assistant.api.model.TripPatch
import ru.miveralta.assistant.api.model.Task
import ru.miveralta.assistant.api.model.Visibility

@Composable
internal fun TripsScreen(owner: UUID, viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val state by viewModel.domainState.trips.collectAsState()
    val members by viewModel.domainState.familyMembers.collectAsState()
    val ideas by viewModel.domainState.ideas.collectAsState()
    val tasks by viewModel.domainState.tasks.collectAsState()
    val sourceCaptures = rememberSourceCaptures(owner, viewModel)
    var query by remember { mutableStateOf("") }
    var dateHistory by remember { mutableStateOf<List<TripDateChange>?>(null) }
    var historyError by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(owner) {
        viewModel.domainState.refreshFamilyMembers(owner)
        viewModel.domainState.refreshIdeas(owner, query = null)
        viewModel.domainState.refreshTasks(owner)
    }
    LaunchedEffect(owner, query) { viewModel.domainState.refreshTrips(owner, query = query) }
    TripsScreenContent(
        state = state,
        members = members,
        ideas = ideas,
        tasks = tasks,
        sourceCaptures = sourceCaptures.list,
        query = query,
        onQueryChange = { query = it },
        dateHistory = dateHistory,
        historyError = historyError,
        onRetry = {
            viewModel.domainState.refreshTrips(owner, query = query)
            viewModel.domainState.refreshFamilyMembers(owner)
            viewModel.domainState.refreshIdeas(owner, query = null)
            viewModel.domainState.refreshTasks(owner)
        },
        onCreate = { key, body -> viewModel.domainState.createTrip(owner, key, body) },
        onUpdate = { trip, body -> viewModel.domainState.updateTrip(owner, trip.id, body) },
        onArchive = { trip -> viewModel.domainState.archiveTrip(owner, trip.id) },
        onLoadMore = { viewModel.domainState.loadMoreTrips(owner) },
        onLoadMoreSourceCaptures = sourceCaptures.loadMore,
        onRetrySourceCaptures = sourceCaptures.retry,
        onPreparationStatus = { trip, item, status ->
            viewModel.domainState.updateTripPreparationItem(
                owner,
                trip.id,
                item.id,
                PreparationItemPatch(status),
            )
        },
        onLoadHistory = { trip ->
            dateHistory = null
            historyError = null
            try {
                dateHistory = viewModel.domainState.tripDateHistory(owner, trip.id)
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                historyError = error.message ?: error.javaClass.simpleName
            }
        },
        modifier = modifier,
    )
}

@Composable
internal fun TripsScreenContent(
    state: DomainListUiState<Trip>,
    members: DomainListUiState<FamilyMember>,
    dateHistory: List<TripDateChange>?,
    historyError: String? = null,
    onRetry: () -> Unit,
    onCreate: suspend (UUID, TripCreate) -> Unit,
    onUpdate: suspend (Trip, TripPatch) -> Unit,
    onArchive: suspend (Trip) -> Unit,
    onPreparationStatus: suspend (Trip, ru.miveralta.assistant.api.model.PreparationItem, PreparationStatus) -> Unit,
    onLoadHistory: suspend (Trip) -> Unit,
    onLoadMore: () -> Unit = {},
    ideas: DomainListUiState<Idea> = DomainListUiState(),
    tasks: DomainListUiState<Task> = DomainListUiState(),
    sourceCaptures: DomainListUiState<Capture> = DomainListUiState(),
    onLoadMoreSourceCaptures: () -> Unit = {},
    onRetrySourceCaptures: () -> Unit = {},
    query: String = "",
    onQueryChange: (String) -> Unit = {},
    modifier: Modifier = Modifier,
) {
    var editing by remember { mutableStateOf<Trip?>(null) }
    var showingForm by remember { mutableStateOf(false) }
    var archiving by remember { mutableStateOf<Trip?>(null) }
    var historyTrip by remember { mutableStateOf<Trip?>(null) }
    var destination by remember { mutableStateOf("") }
    var startDate by remember { mutableStateOf("") }
    var endDate by remember { mutableStateOf("") }
    var preparationText by remember { mutableStateOf("") }
    var visibility by remember { mutableStateOf(Visibility.FAMILY) }
    var participantIds by remember { mutableStateOf(setOf<UUID>()) }
    var ideaIds by remember { mutableStateOf(setOf<UUID>()) }
    var taskIds by remember { mutableStateOf(setOf<UUID>()) }
    var sourceCaptureIds by remember { mutableStateOf(setOf<UUID>()) }
    val scope = rememberCoroutineScope()
    val preparations = preparationText.split(',').map(String::trim).filter(String::isNotEmpty)
    val createKey = remember(
        destination, startDate, endDate, preparationText, visibility, participantIds, ideaIds, taskIds,
        sourceCaptureIds,
    ) { UUID.randomUUID() }

    Column(
        modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        DomainLoadPanel(state.loadState, state.error, R.string.trip_empty, onRetry)
        OutlinedTextField(
            value = query,
            onValueChange = onQueryChange,
            label = { Text(stringResource(R.string.trip_search)) },
            modifier = Modifier.fillMaxWidth().testTag("trip-search"),
            singleLine = true,
        )
        if (state.loadState != DomainLoadState.LOADING &&
            state.loadState != DomainLoadState.UNAVAILABLE
        ) {
            Button(onClick = {
                editing = null
                destination = ""
                startDate = ""
                endDate = ""
                preparationText = ""
                visibility = Visibility.FAMILY
                participantIds = emptySet()
                ideaIds = emptySet()
                taskIds = emptySet()
                sourceCaptureIds = emptySet()
                showingForm = true
            }) { Text(stringResource(R.string.trip_add)) }
        }
        state.items.forEach { trip ->
            Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                Text(trip.destination, style = MaterialTheme.typography.titleMedium)
                Text(
                    stringResource(
                        R.string.trip_dates_value,
                        trip.startDate ?: stringResource(R.string.trip_date_unscheduled),
                        trip.endDate ?: stringResource(R.string.trip_date_unscheduled),
                    ),
                )
                Text(
                    stringResource(
                        R.string.trip_visibility_value,
                        stringResource(visibilityLabel(trip.visibility)),
                    ),
                )
                if (trip.participants.isNotEmpty()) {
                    Text(
                        stringResource(
                            R.string.trip_participants_value,
                            trip.participants.joinToString { it.displayName },
                        ),
                    )
                }
                val linkedRecords = (trip.ideas + trip.tasks + trip.sourceCaptures)
                    .map { it.title }.filter(String::isNotBlank)
                if (linkedRecords.isNotEmpty()) {
                    Text(stringResource(R.string.trip_linked_value, linkedRecords.joinToString()))
                }
                trip.preparationItems.forEach { item ->
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(
                            stringResource(
                                R.string.trip_preparation_value,
                                item.name,
                                stringResource(
                                    if (item.status == PreparationStatus.PACKED) {
                                        R.string.trip_packed
                                    } else {
                                        R.string.trip_needed
                                    },
                                ),
                            ),
                            modifier = Modifier.weight(1f),
                        )
                        TextButton(onClick = {
                            scope.launch {
                                runScreenMutation {
                                    onPreparationStatus(
                                        trip,
                                        item,
                                        if (item.status == PreparationStatus.PACKED) {
                                            PreparationStatus.NEEDED
                                        } else {
                                            PreparationStatus.PACKED
                                        },
                                    )
                                }
                            }
                        }) {
                            Text(
                                stringResource(
                                    if (item.status == PreparationStatus.PACKED) {
                                        R.string.trip_mark_needed
                                    } else {
                                        R.string.trip_mark_packed
                                    },
                                ),
                            )
                        }
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = {
                        editing = trip
                        destination = trip.destination
                        startDate = trip.startDate.orEmpty()
                        endDate = trip.endDate.orEmpty()
                        preparationText = trip.preparationItems.joinToString { it.name }
                        visibility = trip.visibility
                        participantIds = trip.participants.map { it.id }.toSet()
                        ideaIds = trip.ideas.map { it.id }.toSet()
                        taskIds = trip.tasks.map { it.id }.toSet()
                        sourceCaptureIds = trip.sourceCaptures.map { it.id }.toSet()
                        showingForm = true
                    }) { Text(stringResource(R.string.trip_edit)) }
                    TextButton(onClick = {
                        historyTrip = trip
                        scope.launch {
                            runScreenMutation {
                                onLoadHistory(trip)
                            }
                        }
                    }) { Text(stringResource(R.string.trip_date_history)) }
                    TextButton(onClick = { archiving = trip }) {
                        Text(stringResource(R.string.trip_archive))
                    }
                }
            }
        }
        DomainLoadMore(state, onLoadMore)
    }

    if (showingForm) {
        AlertDialog(
            onDismissRequest = { showingForm = false },
            title = { Text(stringResource(if (editing == null) R.string.trip_add else R.string.trip_edit)) },
            text = {
                Column(
                    Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (state.error != null) DomainActionError()
                    OutlinedTextField(
                        value = destination,
                        onValueChange = { destination = it },
                        label = { Text(stringResource(R.string.trip_destination)) },
                        modifier = Modifier.fillMaxWidth().testTag("trip-destination"),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = startDate,
                        onValueChange = { startDate = it },
                        label = { Text(stringResource(R.string.trip_start_date)) },
                        modifier = Modifier.fillMaxWidth().testTag("trip-start-date"),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = endDate,
                        onValueChange = { endDate = it },
                        label = { Text(stringResource(R.string.trip_end_date)) },
                        modifier = Modifier.fillMaxWidth().testTag("trip-end-date"),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = preparationText,
                        onValueChange = { preparationText = it },
                        label = { Text(stringResource(R.string.trip_preparation)) },
                        modifier = Modifier.fillMaxWidth().testTag("trip-preparation"),
                        supportingText = {
                            Text(
                                stringResource(
                                    if (editing == null) R.string.trip_preparation_hint
                                    else R.string.trip_preparation_edit_hint,
                                ),
                            )
                        },
                    )
                    VisibilityPicker(visibility) { visibility = it }
                    Text(stringResource(R.string.trip_participants))
                    if (members.loadState == DomainLoadState.LOADING) {
                        Text(stringResource(R.string.trip_members_loading))
                    } else {
                        members.items.forEach { member ->
                            Row(
                                Modifier.fillMaxWidth().toggleable(
                                    value = member.id in participantIds,
                                    role = Role.Checkbox,
                                    onValueChange = { checked ->
                                        participantIds = if (checked) {
                                            participantIds + member.id
                                        } else {
                                            participantIds - member.id
                                        }
                                    },
                                ).testTag("trip-participant-${member.id}"),
                            ) {
                                Checkbox(
                                    checked = member.id in participantIds,
                                    onCheckedChange = null,
                                )
                                Text(member.displayName)
                            }
                        }
                    }
                    Text(stringResource(R.string.trip_linked_ideas))
                    if (ideas.loadState == DomainLoadState.LOADING) {
                        Text(stringResource(R.string.trip_ideas_loading))
                    } else {
                        ideas.items.forEach { idea ->
                            Row(
                                Modifier.fillMaxWidth().toggleable(
                                    value = idea.id in ideaIds,
                                    role = Role.Checkbox,
                                    onValueChange = { checked ->
                                        ideaIds = if (checked) ideaIds + idea.id else ideaIds - idea.id
                                    },
                                ).testTag("trip-idea-${idea.id}"),
                            ) {
                                Checkbox(checked = idea.id in ideaIds, onCheckedChange = null)
                                Text(idea.title)
                            }
                        }
                    }
                    Text(stringResource(R.string.trip_linked_tasks))
                    if (tasks.loadState == DomainLoadState.LOADING) {
                        Text(stringResource(R.string.trip_tasks_loading))
                    } else {
                        tasks.items.forEach { task ->
                            Row(
                                Modifier.fillMaxWidth().toggleable(
                                    value = task.id in taskIds,
                                    role = Role.Checkbox,
                                    onValueChange = { checked ->
                                        taskIds = if (checked) taskIds + task.id else taskIds - task.id
                                    },
                                ).testTag("trip-task-${task.id}"),
                            ) {
                                Checkbox(checked = task.id in taskIds, onCheckedChange = null)
                                Text(task.title)
                            }
                        }
                    }
                    CaptureLinksPicker(
                        state = sourceCaptures,
                        existing = editing?.sourceCaptures.orEmpty(),
                        selectedIds = sourceCaptureIds,
                        onSelectionChange = { sourceCaptureIds = it },
                        tagPrefix = "trip-source-capture",
                        onLoadMore = onLoadMoreSourceCaptures,
                        onRetry = onRetrySourceCaptures,
                    )
                }
            },
            confirmButton = {
                TextButton(
                    enabled = destination.isNotBlank(),
                    onClick = {
                        val current = editing
                        val normalizedStart = startDate.trim().ifEmpty { null }
                        val normalizedEnd = endDate.trim().ifEmpty { null }
                        scope.launch {
                            if (runScreenMutation {
                                if (current == null) {
                                    onCreate(
                                        createKey,
                                        TripCreate(
                                            destination = destination.trim(),
                                            startDate = normalizedStart,
                                            endDate = normalizedEnd,
                                            visibility = visibility,
                                            participantIds = participantIds.toList(),
                                            preparationItems = preparations.map(::PreparationItemCreate),
                                            ideaIds = ideaIds.toList(),
                                            taskIds = taskIds.toList(),
                                            sourceCaptureIds = sourceCaptureIds.toList(),
                                        ),
                                    )
                                } else {
                                    onUpdate(
                                        current,
                                        TripPatch(
                                            destination = destination.trim(),
                                            startDate = normalizedStart,
                                            endDate = normalizedEnd,
                                            visibility = visibility,
                                            participantIds = participantIds.toList(),
                                            preparationItems = preparations.map(::PreparationItemCreate),
                                            ideaIds = ideaIds.toList(),
                                            taskIds = taskIds.toList(),
                                            sourceCaptureIds = sourceCaptureIds.toList(),
                                        ),
                                    )
                                }
                            }) {
                                showingForm = false
                            }
                        }
                    },
                ) { Text(stringResource(R.string.trip_save)) }
            },
            dismissButton = {
                TextButton(onClick = { showingForm = false }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
    archiving?.let { trip ->
        AlertDialog(
            onDismissRequest = { archiving = null },
            title = { Text(stringResource(R.string.trip_archive_title)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(stringResource(R.string.trip_archive_body, trip.destination))
                    if (state.error != null) DomainActionError()
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    scope.launch {
                        if (runScreenMutation { onArchive(trip) }) {
                            archiving = null
                        }
                    }
                }) {
                    Text(stringResource(R.string.trip_archive_confirm))
                }
            },
            dismissButton = {
                TextButton(onClick = { archiving = null }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
    historyTrip?.let { trip ->
        AlertDialog(
            onDismissRequest = { historyTrip = null },
            title = { Text(stringResource(R.string.trip_date_history_title, trip.destination)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    when {
                        historyError != null -> {
                            Text(stringResource(R.string.trip_history_failed), color = MaterialTheme.colorScheme.error)
                        }
                        dateHistory == null -> Text(stringResource(R.string.trip_history_loading))
                        dateHistory.isEmpty() -> Text(stringResource(R.string.trip_history_empty))
                        else -> dateHistory.forEach { change ->
                            Text(
                                stringResource(
                                    R.string.trip_history_entry,
                                    change.oldStartDate ?: stringResource(R.string.trip_date_unscheduled),
                                    change.newStartDate ?: stringResource(R.string.trip_date_unscheduled),
                                    change.oldEndDate ?: stringResource(R.string.trip_date_unscheduled),
                                    change.newEndDate ?: stringResource(R.string.trip_date_unscheduled),
                                ),
                            )
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { historyTrip = null }) {
                    Text(stringResource(R.string.action_close))
                }
            },
        )
    }
}
