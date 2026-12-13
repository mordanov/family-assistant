package ru.miveralta.assistant.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import java.io.File
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.api.ApiException
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.CaptureSource
import ru.miveralta.assistant.api.model.CaptureStatus
import ru.miveralta.assistant.api.model.Interaction
import ru.miveralta.assistant.api.model.InteractionStatus
import ru.miveralta.assistant.api.model.InteractionType
import ru.miveralta.assistant.api.model.Message
import ru.miveralta.assistant.api.model.MessageRole
import ru.miveralta.assistant.api.model.ResolveRequest
import ru.miveralta.assistant.capture.CaptureFile
import ru.miveralta.assistant.capture.CaptureInputException
import ru.miveralta.assistant.capture.CaptureProblem
import ru.miveralta.assistant.capture.PendingCapture
import ru.miveralta.assistant.capture.SharedCapture
import ru.miveralta.assistant.capture.readShare

@Composable
internal fun ChatScreen(owner: UUID, viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val conversation by viewModel.conversation.collectAsState()
    val rows by remember(owner) { viewModel.captures.observe(owner) }.collectAsState(emptyList())
    val incoming by viewModel.incomingShare.collectAsState()
    val accountShare = incoming?.takeIf { it.owner == owner }
    val lifecycleOwner = LocalLifecycleOwner.current
    val scope = rememberCoroutineScope()
    val voice = rememberVoicePreview()
    val listState = rememberLazyListState()
    var draft by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf<Int?>(null) }
    var shared by remember(accountShare) { mutableStateOf<SharedCapture?>(null) }
    var received by remember { mutableStateOf(false) }
    var captureStatuses by remember { mutableStateOf<Map<String, CaptureStatus>>(emptyMap()) }
    val snapshot = conversation.snapshot
    val showLoading = conversation.loading && snapshot == null
    val showUnavailable = conversation.unavailable
    val showEmpty = snapshot != null && snapshot.messages.isEmpty() && !conversation.loading
    val showOlder = snapshot?.olderCursor != null
    val messageCaptureIds = snapshot?.messages.orEmpty().mapNotNull { it.captureId?.toString() }.toSet()
    val unsent = rows.filter { it.state != "sent" }
    val sentRows = rows
        .filter { it.state == "sent" && it.serverId != null }
        .take(3)
    val recentSent = sentRows.filter { it.serverId !in messageCaptureIds }

    fun enqueue(
        source: CaptureSource,
        text: String? = null,
        url: String? = null,
        shares: List<CaptureFile> = emptyList(),
        recording: File? = null,
        onSaved: () -> Unit = {},
    ) {
        if (busy) return
        busy = true
        received = false
        problem = null
        scope.launch {
            try {
                viewModel.captures.enqueue(owner, source, text, url, shares, recording)
                onSaved()
                received = true
            } catch (e: CancellationException) {
                throw e
            } catch (e: CaptureInputException) {
                problem = e.problem.chatLabel()
            } catch (_: Exception) {
                problem = CaptureProblem.UNREADABLE.chatLabel()
            } finally {
                busy = false
            }
        }
    }

    LaunchedEffect(accountShare) {
        val current = accountShare ?: return@LaunchedEffect
        try {
            shared = readShare(current.intent)
            problem = null
        } catch (e: CaptureInputException) {
            problem = e.problem.chatLabel()
            viewModel.incomingShare.compareAndSet(current, null)
        } catch (_: RuntimeException) {
            problem = CaptureProblem.UNREADABLE.chatLabel()
            viewModel.incomingShare.compareAndSet(current, null)
        }
    }

    LaunchedEffect(owner, sentRows.map { it.serverId }) {
        lifecycleOwner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            recentSent.forEach { row ->
                val captureId = UUID.fromString(requireNotNull(row.serverId))
                var refreshed = false
                viewModel.observeCapture(owner, captureId)
                    .catch { error ->
                        if (error is CancellationException) throw error
                        viewModel.capturePollingFailed(owner)
                    }
                    .collect { capture ->
                        captureStatuses = captureStatuses + (capture.id.toString() to capture.status)
                        if (!refreshed || capture.status !in PROCESSING_STATUSES) {
                            viewModel.refreshConversation(owner)
                            refreshed = true
                        }
                    }
            }
        }
    }

    LaunchedEffect(owner, lifecycleOwner) {
        lifecycleOwner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                viewModel.refreshConversation(owner, automatic = true)
                delay(5_000)
            }
        }
    }

    LaunchedEffect(snapshot?.messages?.lastOrNull()?.id, unsent.size, recentSent.size) {
        val turns = snapshot?.messages.orEmpty().size + unsent.size + recentSent.size
        val headers = listOf(showLoading, showUnavailable, showEmpty, showOlder).count { it }
        if (turns > 0) listState.animateScrollToItem(headers + turns - 1)
    }

    Column(modifier.fillMaxSize().imePadding()) {
        LazyColumn(
            state = listState,
            modifier = Modifier.weight(1f).fillMaxWidth().padding(horizontal = 16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            if (showLoading) {
                item { Text(stringResource(R.string.chat_loading)) }
            }
            if (showUnavailable) {
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(stringResource(R.string.chat_unavailable))
                        TextButton(onClick = { viewModel.refreshConversation(owner) }) {
                            Text(stringResource(R.string.chat_retry))
                        }
                    }
                }
            }
            if (showEmpty) {
                item { Text(stringResource(R.string.chat_empty)) }
            }
            snapshot?.let { current ->
                if (showOlder) item {
                    TextButton(
                        enabled = !conversation.loading,
                        onClick = { viewModel.loadOlderConversation(owner) },
                    ) { Text(stringResource(R.string.chat_load_older)) }
                }
                items(current.messages, key = { "message-${it.id}" }) { message ->
                    ConversationTurn(message, owner, viewModel)
                }
            }
            items(unsent, key = { "local-${it.id}" }) { row ->
                LocalCaptureTurn(row, captureStatuses[row.serverId])
                if (row.state == "failed") {
                    row.problem?.let { problem ->
                        Text(stringResource(CaptureProblem.valueOf(problem).chatLabel()))
                    }
                    TextButton(onClick = { scope.launch { viewModel.captures.retry(owner, row.id) } }) {
                        Text(stringResource(R.string.capture_retry))
                    }
                }
            }
            items(recentSent, key = { "sent-${it.id}" }) { row ->
                LocalCaptureTurn(row, captureStatuses[row.serverId])
            }
        }
        ChatComposer(
            draft = draft,
            onDraftChange = { draft = it },
            onSend = {
                val text = draft
                enqueue(CaptureSource.CHAT_TEXT, text = text) { draft = "" }
            },
            enabled = !busy,
        )
        VoiceCapture(voice, busy) { file ->
            enqueue(CaptureSource.CHAT_VOICE, recording = file, onSaved = voice::discard)
        }
        if (busy) Text(stringResource(R.string.capture_preparing), Modifier.padding(horizontal = 16.dp))
        if (received) Text(stringResource(R.string.chat_saved_locally), Modifier.padding(horizontal = 16.dp))
        problem?.let { Text(stringResource(it), Modifier.padding(horizontal = 16.dp)) }
    }

    shared?.let { share ->
        AlertDialog(
            onDismissRequest = { if (!busy) viewModel.incomingShare.compareAndSet(accountShare, null) },
            title = { Text(stringResource(R.string.capture_share_title)) },
            text = {
                Column {
                    (share.content.text ?: share.content.url)?.let { Text(it.take(600)) }
                    if (share.files.isNotEmpty()) {
                        Text(stringResource(R.string.capture_file_count, share.files.size))
                    }
                    if (busy) Text(stringResource(R.string.capture_preparing))
                    problem?.let { Text(stringResource(it)) }
                }
            },
            confirmButton = {
                TextButton(enabled = !busy, onClick = {
                    enqueue(
                        share.content.source,
                        share.content.text,
                        share.content.url,
                        share.files,
                    ) { viewModel.incomingShare.compareAndSet(accountShare, null) }
                }) { Text(stringResource(R.string.capture_send)) }
            },
            dismissButton = {
                TextButton(enabled = !busy, onClick = {
                    viewModel.incomingShare.compareAndSet(accountShare, null)
                }) { Text(stringResource(R.string.action_cancel)) }
            },
        )
    }
}

@Composable
internal fun ChatComposer(
    draft: String,
    onDraftChange: (String) -> Unit,
    onSend: () -> Unit,
    enabled: Boolean = true,
) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 8.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        OutlinedTextField(
            value = draft,
            onValueChange = onDraftChange,
            label = { Text(stringResource(R.string.chat_input)) },
            modifier = Modifier.weight(1f).testTag("chat-input"),
            enabled = enabled,
        )
        Button(enabled = enabled && draft.isNotBlank(), onClick = onSend) {
            Text(stringResource(R.string.chat_send))
        }
    }
}

@Composable
private fun ConversationTurn(message: Message, owner: UUID, viewModel: AppViewModel) {
    val body = message.text
        ?: message.results.joinToString("\n") { it.summary }
        .ifBlank { stringResource(R.string.chat_no_text) }
    Column {
        Text(
            stringResource(if (message.role == MessageRole.USER) R.string.chat_you else R.string.chat_assistant),
            style = MaterialTheme.typography.labelMedium,
        )
        Surface(
            color = if (message.role == MessageRole.USER) {
                MaterialTheme.colorScheme.secondaryContainer
            } else {
                MaterialTheme.colorScheme.surfaceVariant
            },
            shape = MaterialTheme.shapes.medium,
        ) {
            Text(body, Modifier.fillMaxWidth().padding(12.dp))
        }
        message.interaction?.let { interaction ->
            InteractionCard(interaction) { request, idempotencyKey ->
                viewModel.resolveInteraction(owner, interaction.id, idempotencyKey, request)
            }
        }
        HorizontalDivider()
    }
}

@Composable
internal fun InteractionCard(
    interaction: Interaction,
    onResolve: suspend (ResolveRequest, UUID) -> Unit,
) {
    val scope = rememberCoroutineScope()
    var answer by remember(interaction.id) { mutableStateOf("") }
    var resolving by remember(interaction.id) { mutableStateOf(false) }
    var resolved by remember(interaction.id) {
        mutableStateOf(interaction.status != InteractionStatus.PENDING)
    }
    var error by remember(interaction.id) { mutableStateOf<Int?>(null) }
    var previousRequest by remember(interaction.id) { mutableStateOf<ResolveRequest?>(null) }
    var previousKey by remember(interaction.id) { mutableStateOf<UUID?>(null) }

    fun submit(request: ResolveRequest) {
        if (resolving) return
        val key = if (request == previousRequest) {
            requireNotNull(previousKey)
        } else {
            UUID.randomUUID()
        }
        previousRequest = request
        previousKey = key
        resolving = true
        error = null
        scope.launch {
            try {
                onResolve(request, key)
                resolved = true
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                error = when ((e as? ApiException)?.code) {
                    "interaction_stale" -> R.string.interaction_stale
                    "interaction_expired" -> R.string.interaction_expired
                    else -> R.string.interaction_failed
                }
            } finally {
                resolving = false
            }
        }
    }

    Surface(
        color = MaterialTheme.colorScheme.tertiaryContainer,
        shape = MaterialTheme.shapes.medium,
    ) {
        Column(
            modifier = Modifier.fillMaxWidth().padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Text(interaction.prompt, style = MaterialTheme.typography.titleSmall)
            when {
                resolved -> Text(stringResource(R.string.interaction_resolved))
                interaction.status != InteractionStatus.PENDING -> {
                    Text(stringResource(interaction.status.label()))
                }
                interaction.type == InteractionType.CONFIRMATION -> {
                    val action = interaction.proposedAction
                    if (action == null) {
                        Text(stringResource(R.string.interaction_failed))
                    } else {
                        Text(action.summary)
                        action.details.forEach { detail -> Text("${detail.label}: ${detail.value}") }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Button(
                                enabled = !resolving,
                                onClick = { submit(ResolveRequest.Confirm(action.actionDigest)) },
                            ) { Text(stringResource(R.string.interaction_confirm)) }
                            TextButton(
                                enabled = !resolving,
                                onClick = { submit(ResolveRequest.Reject) },
                            ) { Text(stringResource(R.string.interaction_reject)) }
                        }
                    }
                }
                interaction.type == InteractionType.CHOICE -> {
                    interaction.options.forEach { option ->
                        Button(
                            enabled = !resolving,
                            onClick = { submit(ResolveRequest.Choose(option.id)) },
                        ) { Text(option.label) }
                    }
                    TextButton(
                        enabled = !resolving,
                        onClick = { submit(ResolveRequest.Reject) },
                    ) { Text(stringResource(R.string.interaction_reject)) }
                }
                else -> {
                    OutlinedTextField(
                        value = answer,
                        onValueChange = { answer = it },
                        label = { Text(stringResource(R.string.interaction_answer)) },
                        enabled = !resolving,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(
                            enabled = !resolving && answer.isNotBlank(),
                            onClick = { submit(ResolveRequest.Answer(answer.trim())) },
                        ) { Text(stringResource(R.string.interaction_submit)) }
                        TextButton(
                            enabled = !resolving,
                            onClick = { submit(ResolveRequest.Reject) },
                        ) { Text(stringResource(R.string.interaction_reject)) }
                    }
                }
            }
            if (resolving) Text(stringResource(R.string.interaction_sending))
            error?.let { Text(stringResource(it)) }
        }
    }
}

@Composable
private fun LocalCaptureTurn(row: PendingCapture, status: CaptureStatus?) {
    Column {
        Text(row.text ?: row.url ?: stringResource(R.string.capture_audio), style = MaterialTheme.typography.bodyLarge)
        Text(
            when (row.state) {
                "uploading" -> stringResource(R.string.capture_uploading)
                "failed" -> stringResource(R.string.capture_failed)
                "sent" -> stringResource(status?.chatLabel() ?: R.string.capture_uploaded)
                else -> stringResource(R.string.capture_queued)
            },
            style = MaterialTheme.typography.labelMedium,
        )
        HorizontalDivider()
    }
}

private val PROCESSING_STATUSES = setOf(CaptureStatus.RECEIVED, CaptureStatus.PROCESSING)

private fun CaptureStatus.chatLabel() = when (this) {
    CaptureStatus.RECEIVED -> R.string.capture_uploaded
    CaptureStatus.PROCESSING -> R.string.capture_processing
    CaptureStatus.PROCESSED -> R.string.capture_processed
    CaptureStatus.NEEDS_REVIEW -> R.string.capture_needs_review
    CaptureStatus.FAILED -> R.string.capture_processing_failed
}

private fun CaptureProblem.chatLabel() = when (this) {
    CaptureProblem.UNSUPPORTED -> R.string.capture_unsupported
    CaptureProblem.TOO_LARGE -> R.string.capture_too_large
    CaptureProblem.TOO_MANY -> R.string.capture_too_many
    CaptureProblem.INVALID -> R.string.capture_invalid
    CaptureProblem.UNREADABLE -> R.string.capture_unreadable
    CaptureProblem.SEND_FAILED -> R.string.capture_send_failed
}

private fun InteractionStatus.label() = when (this) {
    InteractionStatus.PENDING -> R.string.interaction_pending
    InteractionStatus.RESOLVED -> R.string.interaction_resolved
    InteractionStatus.EXPIRED -> R.string.interaction_expired
    InteractionStatus.CANCELLED -> R.string.interaction_cancelled
}
