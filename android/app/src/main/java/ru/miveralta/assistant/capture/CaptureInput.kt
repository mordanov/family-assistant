package ru.miveralta.assistant.capture

import java.io.InputStream
import java.io.OutputStream
import java.net.URI
import java.util.Locale
import ru.miveralta.assistant.api.model.AttachmentKind
import ru.miveralta.assistant.api.model.CaptureSource

internal const val MAX_ATTACHMENT_BYTES = 25L * 1024 * 1024
internal const val MAX_ATTACHMENTS = 10
internal const val MAX_CAPTURE_TEXT = 20_000

enum class CaptureProblem { UNSUPPORTED, TOO_LARGE, TOO_MANY, INVALID, UNREADABLE, SEND_FAILED }

internal class CaptureInputException(val problem: CaptureProblem) : Exception()

internal data class AttachmentFormat(val kind: AttachmentKind, val mediaType: String)
internal data class SharedText(val source: CaptureSource, val text: String?, val url: String?)

internal fun sharedText(value: String): SharedText {
    val uri = runCatching { URI(value) }.getOrNull()
    return if (uri?.host != null &&
        (uri.scheme.equals("https", true) || uri.scheme.equals("http", true))
    ) {
        SharedText(CaptureSource.SHARE_URL, null, value)
    } else {
        SharedText(CaptureSource.SHARE_TEXT, value, null)
    }
}

internal fun attachmentFormat(declared: String?): AttachmentFormat =
    when (val type = declared?.substringBefore(';')?.trim()?.lowercase(Locale.ROOT)) {
        "audio/mp4", "audio/m4a", "audio/x-m4a" -> AttachmentFormat(AttachmentKind.AUDIO, "audio/mp4")
        "image/jpeg", "image/png", "image/webp" -> AttachmentFormat(AttachmentKind.IMAGE, type)
        "application/pdf", "text/plain" -> AttachmentFormat(AttachmentKind.FILE, type)
        else -> throw CaptureInputException(CaptureProblem.UNSUPPORTED)
    }

internal fun copyAttachment(input: InputStream, output: OutputStream, limit: Long = MAX_ATTACHMENT_BYTES) {
    var size = 0L
    val buffer = ByteArray(DEFAULT_BUFFER_SIZE)
    while (true) {
        val count = input.read(buffer)
        if (count == -1) break
        size += count
        if (size > limit) throw CaptureInputException(CaptureProblem.TOO_LARGE)
        output.write(buffer, 0, count)
    }
    if (size == 0L) throw CaptureInputException(CaptureProblem.UNREADABLE)
}
