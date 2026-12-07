package ru.miveralta.assistant.capture

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import ru.miveralta.assistant.api.model.AttachmentKind
import ru.miveralta.assistant.api.model.CaptureSource

class CaptureInputTest {
    @Test
    fun sharesPreserveOriginalTextOrUrl() {
        val url = "https://example.org/%7e?a=1#Fragment"
        assertEquals(SharedText(CaptureSource.SHARE_URL, null, url), sharedText(url))
        val note = "Look at this: $url\n"
        assertEquals(SharedText(CaptureSource.SHARE_TEXT, note, null), sharedText(note))
    }

    @Test
    fun permitsM4aAliasButRejectsUnsupportedTypes() {
        assertEquals(AttachmentKind.AUDIO, attachmentFormat("audio/x-m4a").kind)
        assertEquals("audio/mp4", attachmentFormat("audio/x-m4a").mediaType)
        assertEquals(
            CaptureProblem.UNSUPPORTED,
            assertThrows(CaptureInputException::class.java) { attachmentFormat("application/zip") }.problem,
        )
    }

    @Test
    fun streamLimitDoesNotDependOnProviderMetadata() {
        val output = ByteArrayOutputStream()
        copyAttachment(ByteArrayInputStream(byteArrayOf(1, 2, 3)), output, 3)
        assertEquals(listOf<Byte>(1, 2, 3), output.toByteArray().toList())
        assertEquals(
            CaptureProblem.TOO_LARGE,
            assertThrows(CaptureInputException::class.java) {
                copyAttachment(ByteArrayInputStream(byteArrayOf(1, 2, 3, 4)), ByteArrayOutputStream(), 3)
            }.problem,
        )
    }
}
