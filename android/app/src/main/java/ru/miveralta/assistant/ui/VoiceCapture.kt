package ru.miveralta.assistant.ui

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.media.MediaPlayer
import android.media.MediaRecorder
import android.os.Build
import android.os.SystemClock
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material3.Button
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import java.io.File
import kotlinx.coroutines.delay
import ru.miveralta.assistant.R
import ru.miveralta.assistant.capture.MAX_ATTACHMENT_BYTES

@Composable
internal fun rememberVoicePreview(): VoicePreview {
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val voice = remember { VoicePreview(context) }
    DisposableEffect(voice, lifecycle) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_STOP) {
                if (voice.recording) voice.discard()
                voice.stopPlayback()
            }
        }
        lifecycle.addObserver(observer)
        onDispose {
            lifecycle.removeObserver(observer)
            voice.discard()
        }
    }
    return voice
}

@Composable
internal fun VoiceCapture(voice: VoicePreview, busy: Boolean, onSend: (File) -> Unit) {
    val context = LocalContext.current
    var error by remember { mutableStateOf<Int?>(null) }
    var seconds by remember { mutableStateOf(0L) }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        error = when {
            !granted -> R.string.capture_microphone_denied
            !voice.start() -> R.string.capture_audio_error
            else -> null
        }
        seconds = 0
    }
    LaunchedEffect(voice.recording) {
        if (voice.recording) {
            val start = SystemClock.elapsedRealtime()
            while (true) {
                seconds = (SystemClock.elapsedRealtime() - start) / 1000
                delay(250)
            }
        }
    }
    when {
        voice.recording -> {
            Text(stringResource(R.string.capture_recording, seconds / 60, seconds % 60))
            VoiceCaptureControls(
                recording = true,
                hasPreview = false,
                playing = false,
                enabled = true,
                onStop = { if (!voice.stop()) error = R.string.capture_audio_error },
                onCancel = voice::discard,
                onPlay = {},
                onSend = {},
            )
        }
        voice.preview != null -> {
            VoiceCaptureControls(
                recording = false,
                hasPreview = true,
                playing = voice.playing,
                enabled = !busy,
                onStop = {},
                onCancel = voice::discard,
                onPlay = {
                    if (voice.playing) voice.stopPlayback()
                    else if (!voice.play()) error = R.string.capture_audio_error
                },
                onSend = { voice.preview?.let(onSend) },
            )
        }
        else -> Button(
            modifier = Modifier.fillMaxWidth(),
            enabled = !busy,
            onClick = {
                error = null
                if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
                    PackageManager.PERMISSION_GRANTED
                ) {
                    seconds = 0
                    if (!voice.start()) error = R.string.capture_audio_error
                } else {
                    permission.launch(Manifest.permission.RECORD_AUDIO)
                }
            },
        ) { Text(stringResource(R.string.capture_record_audio)) }
    }
    error?.let { Text(stringResource(it)) }
}

@Composable
internal fun VoiceCaptureControls(
    recording: Boolean,
    hasPreview: Boolean,
    playing: Boolean,
    enabled: Boolean,
    onStop: () -> Unit,
    onCancel: () -> Unit,
    onPlay: () -> Unit,
    onSend: () -> Unit,
) {
    when {
        recording -> Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = enabled, onClick = onStop) { Text(stringResource(R.string.capture_stop)) }
            TextButton(enabled = enabled, onClick = onCancel) {
                Text(stringResource(R.string.action_cancel))
            }
        }
        hasPreview -> {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(enabled = enabled, onClick = onPlay) {
                    Text(stringResource(if (playing) R.string.capture_stop else R.string.capture_play))
                }
                TextButton(enabled = enabled, onClick = onCancel) {
                    Text(stringResource(R.string.action_cancel))
                }
            }
            Button(enabled = enabled, onClick = onSend) {
                Text(stringResource(R.string.capture_send_audio))
            }
        }
    }
}

internal class VoicePreview(private val context: Context) {
    private var recorder: MediaRecorder? = null
    private var player: MediaPlayer? = null
    private var file: File? = null
    var recording by mutableStateOf(false)
        private set
    var preview by mutableStateOf<File?>(null)
        private set
    var playing by mutableStateOf(false)
        private set

    @Suppress("DEPRECATION")
    fun start(): Boolean = runCatching {
        val target = File.createTempFile("voice-", ".m4a", context.cacheDir).also { file = it }
        val audio = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(context) else MediaRecorder()
        recorder = audio
        audio.setAudioSource(MediaRecorder.AudioSource.MIC)
        audio.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
        audio.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
        audio.setOutputFile(target.absolutePath)
        audio.setMaxFileSize(MAX_ATTACHMENT_BYTES)
        audio.setOnInfoListener { source, code, _ ->
            if (source === recorder && code == MediaRecorder.MEDIA_RECORDER_INFO_MAX_FILESIZE_REACHED) stop()
        }
        audio.prepare()
        audio.start()
        recording = true
    }.onFailure { discard() }.isSuccess

    fun stop(): Boolean {
        val audio = recorder ?: return false
        recorder = null
        val stopped = runCatching { audio.stop() }.isSuccess
        audio.release()
        recording = false
        if (stopped && (file?.length() ?: 0L) in 1L..MAX_ATTACHMENT_BYTES) {
            preview = file
            return true
        }
        discard()
        return false
    }

    fun play(): Boolean = runCatching {
        val source = checkNotNull(preview)
        val audio = MediaPlayer().also { player = it }
        audio.setDataSource(source.absolutePath)
        audio.setOnCompletionListener { stopPlayback() }
        audio.prepare()
        audio.start()
        playing = true
    }.onFailure { stopPlayback() }.isSuccess

    fun stopPlayback() {
        player?.release()
        player = null
        playing = false
    }

    fun discard() {
        recorder?.release()
        recorder = null
        recording = false
        stopPlayback()
        file?.delete()
        file = null
        preview = null
    }
}
