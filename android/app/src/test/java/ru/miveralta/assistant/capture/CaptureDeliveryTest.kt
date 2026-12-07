package ru.miveralta.assistant.capture

import java.io.IOException
import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import ru.miveralta.assistant.api.model.CaptureCreate
import ru.miveralta.assistant.api.model.CaptureSource

class CaptureDeliveryTest {
    @Test
    fun crashAfterServerCommitReplaysTheSameAttachmentAndCapture() = runTest {
        val row = PendingCapture(
            id = UUID.randomUUID().toString(),
            owner = UUID.randomUUID().toString(),
            source = CaptureSource.SHARE_FILE.name,
            text = "original note",
            url = null,
            createdAt = Instant.parse("2026-12-06T10:00:00Z").toString(),
            attachments = """["text/plain","image/png"]""",
        )
        val files = mutableMapOf<String, UUID>()
        val captures = mutableMapOf<String, Pair<CaptureCreate, UUID>>()
        suspend fun send(restartedRow: PendingCapture, loseAnswer: Boolean) = deliverCapture(
            restartedRow,
            upload = { key, _, _ -> files.getOrPut(key, UUID::randomUUID) },
            submit = { key, body ->
                val (stored, id) = captures.getOrPut(key) { body to UUID.randomUUID() }
                assertEquals(stored, body)
                if (loseAnswer) throw IOException("disconnected after commit")
                id
            },
        )

        assertTrue(runCatching { send(row, true) }.exceptionOrNull() is IOException)
        val delivered = send(row.copy(), false)

        assertEquals(2, files.size)
        assertEquals(1, captures.size)
        assertEquals(delivered, captures.getValue(row.id).second)
        assertEquals(files.values.toList(), captures.getValue(row.id).first.attachmentIds)
    }

    @Test
    fun restartedWorkerOnlyUploadsFilesWithoutACheckpoint() = runTest {
        val alreadyUploaded = UUID.randomUUID()
        val missingFile = UUID.randomUUID()
        val row = PendingCapture(
            UUID.randomUUID().toString(), UUID.randomUUID().toString(), CaptureSource.SHARE_FILE.name,
            null, null, Instant.now().toString(), """["application/pdf","image/png"]""",
            uploaded = Json.encodeToString(listOf(alreadyUploaded.toString())),
        )
        var progress: List<UUID>? = null
        val captureId = UUID.randomUUID()
        val delivered = deliverCapture(
            row,
            upload = { _, index, _ ->
                assertEquals(1, index)
                missingFile
            },
            submit = { _, body ->
                assertEquals(listOf(alreadyUploaded, missingFile), body.attachmentIds)
                captureId
            },
            checkpoint = { progress = it },
        )
        assertEquals(captureId, delivered)
        assertEquals(listOf(alreadyUploaded, missingFile), progress)
    }
}
