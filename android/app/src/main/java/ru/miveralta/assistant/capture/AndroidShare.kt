package ru.miveralta.assistant.capture

import android.content.Intent
import android.net.Uri
import ru.miveralta.assistant.api.model.CaptureSource

internal data class SharedCapture(
    val content: SharedText,
    val files: List<CaptureFile>,
)

@Suppress("DEPRECATION")
internal fun readShare(intent: Intent): SharedCapture {
    val supplied = when (intent.action) {
        Intent.ACTION_SEND -> listOfNotNull(intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM))
        Intent.ACTION_SEND_MULTIPLE -> intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM).orEmpty()
        else -> throw CaptureInputException(CaptureProblem.INVALID)
    }
    val clip = intent.clipData
    val uris = supplied.ifEmpty {
        if (clip == null) emptyList() else {
            if (clip.itemCount > MAX_ATTACHMENTS) throw CaptureInputException(CaptureProblem.TOO_MANY)
            (0 until clip.itemCount).mapNotNull { clip.getItemAt(it).uri }
        }
    }
    if (uris.size > MAX_ATTACHMENTS) throw CaptureInputException(CaptureProblem.TOO_MANY)
    val text = (intent.getCharSequenceExtra(Intent.EXTRA_TEXT)
        ?: clip?.takeIf { it.itemCount == 1 }?.getItemAt(0)?.text
    )?.toString()?.takeUnless(String::isBlank)
    if (uris.isNotEmpty()) {
        return SharedCapture(
            SharedText(CaptureSource.SHARE_FILE, text, null),
            uris.map { CaptureFile(it, intent.type) },
        )
    }
    return SharedCapture(sharedText(text ?: throw CaptureInputException(CaptureProblem.INVALID)), emptyList())
}
