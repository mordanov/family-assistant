package ru.miveralta.assistant.ui

import java.util.UUID
import java.time.DateTimeException
import java.time.Instant
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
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
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.DomainListUiState
import ru.miveralta.assistant.DomainLoadState
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.FamilyMember
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.RecordRef
import ru.miveralta.assistant.api.model.RecordType
import ru.miveralta.assistant.api.model.Task
import ru.miveralta.assistant.api.model.TaskCreate
import ru.miveralta.assistant.api.model.TaskAssignmentConfirmation
import ru.miveralta.assistant.api.model.TaskPatch
import ru.miveralta.assistant.api.model.TaskPriority
import ru.miveralta.assistant.api.model.TaskStatus
import ru.miveralta.assistant.api.model.Visibility

@Composable
internal fun TasksScreen(
    owner: UUID,
    currentUserId: UUID,
    viewModel: AppViewModel,
    modifier: Modifier = Modifier,
) {
    val state by viewModel.domainState.tasks.collectAsState()
    val members by viewModel.domainState.familyMembers.collectAsState()
    val sourceCaptures = rememberSourceCaptures(owner, viewModel)
    LaunchedEffect(owner) {
        viewModel.domainState.refreshTasks(owner)
        viewModel.domainState.refreshFamilyMembers(owner)
    }
    TasksScreenContent(
        state = state,
        members = members,
        currentUserId = currentUserId,
        onRetry = {
            viewModel.domainState.refreshTasks(owner)
            viewModel.domainState.refreshFamilyMembers(owner)
        },
        onCreate = { key, body -> viewModel.domainState.createTask(owner, key, body) },
        onUpdate = { task, body -> viewModel.domainState.updateTask(owner, task.id, body) },
        onCancel = { task -> viewModel.domainState.cancelTask(owner, task.id) },
        onLoadMore = { viewModel.domainState.loadMoreTasks(owner) },
        sourceCaptures = sourceCaptures.list,
        onLoadMoreSourceCaptures = sourceCaptures.loadMore,
        onRetrySourceCaptures = sourceCaptures.retry,
        modifier = modifier,
    )
}

@Composable
internal fun TasksScreenContent(
    state: DomainListUiState<Task>,
    members: DomainListUiState<FamilyMember>,
    currentUserId: UUID,
    onRetry: () -> Unit,
    onCreate: suspend (UUID, TaskCreate) -> Unit,
    onUpdate: suspend (Task, TaskPatch) -> Unit,
    onCancel: suspend (Task) -> Unit,
    onLoadMore: () -> Unit = {},
    sourceCaptures: DomainListUiState<Capture> = DomainListUiState(),
    onLoadMoreSourceCaptures: () -> Unit = {},
    onRetrySourceCaptures: () -> Unit = {},
    modifier: Modifier = Modifier,
) {
    var editing by remember { mutableStateOf<Task?>(null) }
    var showingForm by remember { mutableStateOf(false) }
    var title by remember { mutableStateOf("") }
    var description by remember { mutableStateOf("") }
    var dueDate by remember { mutableStateOf("") }
    var dueTime by remember { mutableStateOf("") }
    var dueTimezone by remember { mutableStateOf(ZoneId.systemDefault().id) }
    var sourceCaptureIds by remember { mutableStateOf(setOf<UUID>()) }
    var topicsText by remember { mutableStateOf("") }
    var priority by remember { mutableStateOf(TaskPriority.NORMAL) }
    var visibility by remember { mutableStateOf(Visibility.PRIVATE) }
    var assigneeId by remember { mutableStateOf<UUID?>(null) }
    var assignmentConfirmation by remember { mutableStateOf<Pair<String, String>?>(null) }
    var pendingCreate by remember { mutableStateOf<Pair<UUID, TaskCreate>?>(null) }
    var pendingUpdate by remember { mutableStateOf<Pair<Task, TaskPatch>?>(null) }
    val scope = rememberCoroutineScope()
    val dueAt = parseTaskDueAt(dueDate, dueTime, dueTimezone)
    val createKey = remember(
        title, description, dueDate, dueTime, dueTimezone, sourceCaptureIds, topicsText,
        priority, visibility, assigneeId,
    ) {
        UUID.randomUUID()
    }
    val unknownMember = stringResource(R.string.task_unknown_member)

    Column(
        modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        DomainLoadPanel(state.loadState, state.error, R.string.task_empty, onRetry)
        if (state.loadState != DomainLoadState.LOADING &&
            state.loadState != DomainLoadState.UNAVAILABLE
        ) {
            Button(onClick = {
                editing = null
                title = ""
                description = ""
                dueDate = ""
                dueTime = ""
                dueTimezone = ZoneId.systemDefault().id
                sourceCaptureIds = emptySet()
                topicsText = ""
                priority = TaskPriority.NORMAL
                visibility = Visibility.PRIVATE
                assigneeId = null
                showingForm = true
            }) { Text(stringResource(R.string.task_add)) }
        }
        state.items.forEach { task ->
            Column(Modifier.fillMaxWidth().padding(vertical = 4.dp)) {
                Text(task.title, style = MaterialTheme.typography.titleMedium)
                task.description?.takeIf(String::isNotBlank)?.let { Text(it) }
                Text(
                    stringResource(
                        R.string.task_metadata,
                        stringResource(priorityLabel(task.priority)),
                        task.dueDate ?: stringResource(R.string.task_no_due_date),
                        stringResource(visibilityLabel(task.visibility)),
                        members.items.firstOrNull { it.id == task.assigneeId }?.displayName
                            ?: stringResource(R.string.task_unassigned),
                    ),
                )
                task.dueAt?.let { dueAt ->
                    taskDueTime(dueAt, task.dueTimezone).takeIf(String::isNotEmpty)?.let { time ->
                        Text(
                            stringResource(
                                R.string.task_due_time_value,
                                time,
                                task.dueTimezone ?: ZoneId.systemDefault().id,
                            ),
                        )
                    }
                }
                if (task.topics.isNotEmpty()) {
                    Text(stringResource(R.string.task_topics_value, task.topics.joinToString()))
                }
                if (task.sourceCaptures.isNotEmpty()) {
                    Text(
                        stringResource(
                            R.string.task_source_captures_value,
                            task.sourceCaptures.joinToString { it.title },
                        ),
                    )
                }
                Text(stringResource(taskStatusLabel(task.status)))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (task.canEdit) {
                        OutlinedButton(onClick = {
                            editing = task
                            title = task.title
                            description = task.description.orEmpty()
                            dueDate = task.dueDate.orEmpty()
                            dueTime = task.dueAt?.let { taskDueTime(it, task.dueTimezone) }.orEmpty()
                            dueTimezone = task.dueTimezone ?: ZoneId.systemDefault().id
                            sourceCaptureIds = task.sourceCaptures.map { it.id }.toSet()
                            topicsText = task.topics.joinToString()
                            priority = task.priority
                            visibility = task.visibility
                            assigneeId = task.assigneeId
                            showingForm = true
                        }) { Text(stringResource(R.string.task_edit)) }
                    }
                    if (task.canUpdateStatus && task.status == TaskStatus.COMPLETED) {
                        TextButton(onClick = {
                            scope.launch {
                                runScreenMutation {
                                    onUpdate(task, TaskPatch(status = TaskStatus.OPEN))
                                }
                            }
                        }) { Text(stringResource(R.string.task_reopen)) }
                    } else if (task.canUpdateStatus && task.status != TaskStatus.CANCELLED) {
                        TextButton(onClick = {
                            scope.launch {
                                runScreenMutation {
                                    onUpdate(task, TaskPatch(status = TaskStatus.COMPLETED))
                                }
                            }
                        }) { Text(stringResource(R.string.task_complete)) }
                    }
                    if (task.canEdit && task.status != TaskStatus.CANCELLED) {
                        TextButton(onClick = {
                            scope.launch {
                                runScreenMutation {
                                    onCancel(task)
                                }
                            }
                        }) {
                            Text(stringResource(R.string.task_cancel))
                        }
                    }
                }
            }
        }
        DomainLoadMore(state, onLoadMore)
    }

    if (showingForm) {
        AlertDialog(
            onDismissRequest = { showingForm = false },
            title = { Text(stringResource(if (editing == null) R.string.task_add else R.string.task_edit)) },
            text = {
                Column(
                    Modifier.verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    if (state.error != null) DomainActionError()
                    OutlinedTextField(
                        value = title,
                        onValueChange = { title = it },
                        label = { Text(stringResource(R.string.task_title)) },
                        modifier = Modifier.fillMaxWidth().testTag("task-title"),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = description,
                        onValueChange = { description = it },
                        label = { Text(stringResource(R.string.task_description)) },
                        modifier = Modifier.fillMaxWidth(),
                    )
                    OutlinedTextField(
                        value = dueDate,
                        onValueChange = { dueDate = it },
                        label = { Text(stringResource(R.string.task_due_date)) },
                        modifier = Modifier.fillMaxWidth().testTag("task-due-date"),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = dueTime,
                        onValueChange = { dueTime = it },
                        label = { Text(stringResource(R.string.task_due_time)) },
                        modifier = Modifier.fillMaxWidth().testTag("task-due-time"),
                        supportingText = { Text(stringResource(R.string.task_due_time_hint)) },
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = dueTimezone,
                        onValueChange = { dueTimezone = it },
                        label = { Text(stringResource(R.string.task_due_timezone)) },
                        modifier = Modifier.fillMaxWidth().testTag("task-due-timezone"),
                        supportingText = { Text(stringResource(R.string.task_due_timezone_hint)) },
                        singleLine = true,
                    )
                    if (dueTime.isNotBlank() && dueAt == null) {
                        Text(
                            stringResource(R.string.task_due_time_invalid),
                            color = MaterialTheme.colorScheme.error,
                        )
                    }
                    OutlinedTextField(
                        value = topicsText,
                        onValueChange = { topicsText = it },
                        label = { Text(stringResource(R.string.task_topics)) },
                        modifier = Modifier.fillMaxWidth().testTag("task-topics"),
                        supportingText = { Text(stringResource(R.string.task_topics_hint)) },
                    )
                    CaptureLinksPicker(
                        state = sourceCaptures,
                        existing = editing?.sourceCaptures.orEmpty(),
                        selectedIds = sourceCaptureIds,
                        onSelectionChange = { sourceCaptureIds = it },
                        tagPrefix = "task-source-capture",
                        onLoadMore = onLoadMoreSourceCaptures,
                        onRetry = onRetrySourceCaptures,
                    )
                    Text(stringResource(R.string.task_priority))
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        TaskPriority.entries.forEach { option ->
                            FilterChip(
                                selected = priority == option,
                                onClick = { priority = option },
                                label = { Text(stringResource(priorityLabel(option))) },
                            )
                        }
                    }
                    VisibilityPicker(visibility) { visibility = it }
                    Text(stringResource(R.string.task_assignee))
                    members.items.forEach { member ->
                        FilterChip(
                            selected = assigneeId == member.id,
                            onClick = {
                                assigneeId = if (editing == null && assigneeId == member.id) {
                                    null
                                } else {
                                    member.id
                                }
                            },
                            label = { Text(member.displayName) },
                            modifier = Modifier.testTag("task-assignee-${member.id}"),
                        )
                    }
                    if (editing == null || editing?.assigneeId == null) {
                        TextButton(onClick = { assigneeId = null }) {
                            Text(stringResource(R.string.task_unassigned))
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(
                    enabled = title.isNotBlank() && (dueTime.isBlank() || dueAt != null),
                    onClick = {
                        val due = dueDate.trim().ifEmpty { null }
                        val topics = topicsText.split(',').map(String::trim).filter(String::isNotEmpty)
                        val current = editing
                        if (current == null) {
                            val request = TaskCreate(
                                title = title.trim(),
                                description = description.trim().ifEmpty { null },
                                dueDate = due,
                                dueAt = dueAt,
                                dueTimezone = dueAt?.let { dueTimezone.trim() },
                                priority = priority,
                                visibility = visibility,
                                assigneeId = assigneeId,
                                sourceCaptureIds = sourceCaptureIds.toList(),
                                topics = topics,
                            )
                            if (assigneeId != null && assigneeId != currentUserId) {
                                val recipient = members.items.firstOrNull { it.id == assigneeId }?.displayName
                                    ?: unknownMember
                                pendingCreate = createKey to request
                                assignmentConfirmation = title.trim() to recipient
                            } else {
                                scope.launch {
                                    if (runScreenMutation {
                                        onCreate(createKey, request)
                                    }) {
                                        showingForm = false
                                    }
                                }
                            }
                        } else {
                            val patch = TaskPatch(
                                title = title.trim(),
                                description = description.trim(),
                                dueDate = due,
                                dueAt = dueAt,
                                dueTimezone = dueAt?.let { dueTimezone.trim() },
                                priority = priority,
                                visibility = visibility,
                                assigneeId = assigneeId,
                                sourceCaptureIds = sourceCaptureIds.toList(),
                                topics = topics,
                            )
                            if (assigneeId != null && assigneeId != currentUserId) {
                                val recipient = members.items.firstOrNull { it.id == assigneeId }?.displayName
                                    ?: unknownMember
                                pendingUpdate = current to patch
                                assignmentConfirmation = title.trim() to recipient
                            } else {
                                scope.launch {
                                    if (runScreenMutation {
                                        onUpdate(current, patch)
                                    }) {
                                        showingForm = false
                                    }
                                }
                            }
                        }
                        if (assignmentConfirmation != null) showingForm = false
                    },
                ) { Text(stringResource(R.string.task_save)) }
            },
            dismissButton = {
                TextButton(onClick = { showingForm = false }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
    assignmentConfirmation?.let { (taskTitle, recipient) ->
        AlertDialog(
            onDismissRequest = {
                assignmentConfirmation = null
                pendingCreate = null
                pendingUpdate = null
            },
            title = { Text(stringResource(R.string.task_assignment_title)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(stringResource(R.string.task_assignment_body, taskTitle, recipient))
                    if (state.error != null) DomainActionError()
                }
            },
            confirmButton = {
                TextButton(onClick = {
                    scope.launch {
                        if (runScreenMutation {
                            pendingCreate?.let { (key, body) ->
                                onCreate(
                                    key,
                                    body.copy(
                                        assignmentConfirmation = TaskAssignmentConfirmation(
                                            body.title,
                                            requireNotNull(body.assigneeId),
                                        ),
                                    ),
                                )
                            }
                            pendingUpdate?.let { (task, patch) ->
                                onUpdate(
                                    task,
                                    patch.copy(
                                        assignmentConfirmation = TaskAssignmentConfirmation(
                                            patch.title ?: task.title,
                                            requireNotNull(patch.assigneeId),
                                        ),
                                    ),
                                )
                            }
                        }) {
                            assignmentConfirmation = null
                            pendingCreate = null
                            pendingUpdate = null
                        }
                    }
                }) { Text(stringResource(R.string.task_assignment_submit)) }
            },
            dismissButton = {
                TextButton(onClick = {
                    assignmentConfirmation = null
                    pendingCreate = null
                    pendingUpdate = null
                }) { Text(stringResource(R.string.action_cancel)) }
            },
        )
    }
}

private fun parseTaskDueAt(date: String, time: String, timezone: String): Instant? {
    if (time.isBlank()) return null
    return try {
        val local = LocalDateTime.of(LocalDate.parse(date.trim()), LocalTime.parse(time.trim()))
        val zone = ZoneId.of(timezone.trim())
        val offsets = zone.rules.getValidOffsets(local)
        if (offsets.size != 1) return null
        local.atOffset(offsets.single()).toInstant()
    } catch (_: DateTimeException) {
        null
    }
}

private fun taskDueTime(dueAt: Instant, timezone: String?): String =
    runCatching {
        dueAt.atZone(ZoneId.of(timezone ?: ZoneId.systemDefault().id))
            .toLocalTime()
            .format(DateTimeFormatter.ofPattern("HH:mm", Locale.ROOT))
    }.getOrDefault("")

private fun priorityLabel(priority: TaskPriority) = when (priority) {
    TaskPriority.LOW -> R.string.task_priority_low
    TaskPriority.NORMAL -> R.string.task_priority_normal
    TaskPriority.HIGH -> R.string.task_priority_high
}

private fun taskStatusLabel(status: TaskStatus) = when (status) {
    TaskStatus.OPEN -> R.string.task_status_open
    TaskStatus.IN_PROGRESS -> R.string.task_status_in_progress
    TaskStatus.COMPLETED -> R.string.task_status_completed
    TaskStatus.CANCELLED -> R.string.task_status_cancelled
}
