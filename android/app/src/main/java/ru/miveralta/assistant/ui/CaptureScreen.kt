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
import androidx.compose.material3.HorizontalDivider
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
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.CaptureSource
import ru.miveralta.assistant.api.model.CaptureStatus
import ru.miveralta.assistant.capture.CaptureInputException
import ru.miveralta.assistant.capture.CaptureProblem
import ru.miveralta.assistant.capture.PendingCapture
import ru.miveralta.assistant.capture.SharedCapture
import ru.miveralta.assistant.capture.readShare

@Composable
internal fun CaptureScreen(owner: UUID, vm: AppViewModel, history: Boolean, modifier: Modifier) {
    val repository = vm.captures
    val rows by remember(owner) { repository.observe(owner) }.collectAsState(emptyList())
    val incoming by vm.incomingShare.collectAsState()
    val accountShare = incoming?.takeIf { it.owner == owner }
    val scope = rememberCoroutineScope()
    val voice = rememberVoicePreview()
    var note by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf<CaptureProblem?>(null) }
    var shared by remember(accountShare) { mutableStateOf<SharedCapture?>(null) }
    var received by remember { mutableStateOf(false) }
    var remote by remember { mutableStateOf(emptyList<Capture>()) }
    var next by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(false) }
    var historyFailed by remember { mutableStateOf(false) }

    fun enqueue(save: suspend () -> Unit, onSaved: () -> Unit) {
        if (busy) return
        busy = true
        problem = null
        received = false
        scope.launch {
            try {
                save()
                onSaved()
                received = true
            } catch (e: CancellationException) {
                throw e
            } catch (e: CaptureInputException) {
                problem = e.problem
            } catch (_: Exception) {
                problem = CaptureProblem.UNREADABLE
            } finally {
                busy = false
            }
        }
    }

    fun load(cursor: String? = null) {
        if (loading) return
        loading = true
        historyFailed = false
        scope.launch {
            try {
                val page = repository.history(owner, cursor)
                remote = if (cursor == null) page.items else (remote + page.items).distinctBy { it.id }
                next = page.nextCursor
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                historyFailed = true
            } finally {
                loading = false
            }
        }
    }

    LaunchedEffect(accountShare) {
        val current = accountShare ?: return@LaunchedEffect
        try {
            shared = readShare(current.intent)
            problem = null
        } catch (e: CaptureInputException) {
            problem = e.problem
            vm.incomingShare.compareAndSet(current, null)
        } catch (_: RuntimeException) {
            problem = CaptureProblem.UNREADABLE
            vm.incomingShare.compareAndSet(current, null)
        }
    }
    LaunchedEffect(history) {
        if (history) { if (voice.recording) voice.discard() else voice.stopPlayback() }
    }
    LaunchedEffect(history, rows.count { it.state == "sent" }) { if (history) load() }

    val serverIds = remote.map { it.id.toString() }.toSet()
    val local = if (history) rows.filter { it.serverId !in serverIds } else rows.filter { it.state != "sent" }
    LazyColumn(
        modifier = modifier.fillMaxSize().padding(horizontal = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (!history) {
                    OutlinedTextField(
                        value = note,
                        onValueChange = { note = it },
                        label = { Text(stringResource(R.string.capture_note)) },
                        modifier = Modifier.fillMaxWidth(),
                        enabled = !busy,
                    )
                    Button(enabled = !busy && note.isNotBlank(), onClick = {
                        val original = note
                        enqueue({ repository.enqueue(owner, CaptureSource.CHAT_TEXT, text = original) }, { note = "" })
                    }) { Text(stringResource(R.string.capture_send)) }
                    VoiceCapture(voice, busy) { file ->
                        enqueue({ repository.enqueue(owner, CaptureSource.CHAT_VOICE, recording = file) }, voice::discard)
                    }
                } else {
                    TextButton(enabled = !loading, onClick = { load() }) {
                        Text(stringResource(R.string.capture_refresh))
                    }
                    if (loading) Text(stringResource(R.string.capture_loading))
                    if (historyFailed) Text(stringResource(R.string.capture_history_unavailable))
                    if (!loading && !historyFailed && local.isEmpty() && remote.isEmpty()) {
                        Text(stringResource(R.string.capture_history_empty))
                    }
                }
                if (busy) Text(stringResource(R.string.capture_preparing))
                if (received) Text(stringResource(R.string.capture_saved_locally))
                problem?.let { Text(stringResource(it.label())) }
            }
        }
        items(local, key = { "local-${it.id}" }) { row ->
            QueueRow(row) { scope.launch { repository.retry(owner, row.id) } }
        }
        if (history) {
            items(remote, key = { "server-${it.id}" }) { capture ->
                Column {
                    HorizontalDivider()
                    Text(capture.original.text ?: capture.original.url ?: stringResource(capture.source.label()))
                    Text(stringResource(capture.status.label()))
                }
            }
            if (next != null) item {
                TextButton(enabled = !loading, onClick = { next?.let { load(it) } }) {
                    Text(stringResource(R.string.capture_more))
                }
            }
        }
    }
    shared?.let { share ->
        AlertDialog(
            onDismissRequest = { if (!busy) vm.incomingShare.compareAndSet(accountShare, null) },
            title = { Text(stringResource(R.string.capture_share_title)) },
            text = {
                Column {
                    (share.content.text ?: share.content.url)?.let { Text(it.take(600)) }
                    if (share.files.isNotEmpty()) Text(stringResource(R.string.capture_file_count, share.files.size))
                    if (busy) Text(stringResource(R.string.capture_preparing))
                    problem?.let { Text(stringResource(it.label())) }
                }
            },
            confirmButton = {
                TextButton(enabled = !busy, onClick = {
                    enqueue(
                        { repository.enqueue(owner, share.content.source, share.content.text, share.content.url, share.files) },
                        { vm.incomingShare.compareAndSet(accountShare, null) },
                    )
                }) { Text(stringResource(R.string.capture_send)) }
            },
            dismissButton = {
                TextButton(enabled = !busy, onClick = { vm.incomingShare.compareAndSet(accountShare, null) }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
}

@Composable
private fun QueueRow(row: PendingCapture, onRetry: () -> Unit) {
    Column {
        HorizontalDivider()
        Text(row.text ?: row.url ?: stringResource(CaptureSource.valueOf(row.source).label()))
        val state = when (row.state) {
            "uploading" -> R.string.capture_uploading
            "failed" -> R.string.capture_failed
            "sent" -> R.string.capture_uploaded
            else -> R.string.capture_queued
        }
        Text(stringResource(state))
        if (row.state == "failed") {
            row.problem?.let { Text(stringResource(CaptureProblem.valueOf(it).label())) }
            TextButton(onClick = onRetry) { Text(stringResource(R.string.capture_retry)) }
        }
    }
}

private fun CaptureProblem.label() = when (this) {
    CaptureProblem.UNSUPPORTED -> R.string.capture_unsupported
    CaptureProblem.TOO_LARGE -> R.string.capture_too_large
    CaptureProblem.TOO_MANY -> R.string.capture_too_many
    CaptureProblem.INVALID -> R.string.capture_invalid
    CaptureProblem.UNREADABLE -> R.string.capture_unreadable
    CaptureProblem.SEND_FAILED -> R.string.capture_send_failed
}

private fun CaptureSource.label() = when (this) {
    CaptureSource.CHAT_TEXT, CaptureSource.SHARE_TEXT -> R.string.capture_note
    CaptureSource.CHAT_VOICE -> R.string.capture_audio
    CaptureSource.SHARE_URL -> R.string.capture_link
    CaptureSource.SHARE_FILE -> R.string.capture_files
}

private fun CaptureStatus.label() = when (this) {
    CaptureStatus.RECEIVED -> R.string.capture_uploaded
    CaptureStatus.PROCESSING -> R.string.capture_processing
    CaptureStatus.PROCESSED -> R.string.capture_processed
    CaptureStatus.NEEDS_REVIEW -> R.string.capture_needs_review
    CaptureStatus.FAILED -> R.string.capture_processing_failed
}
