package ru.miveralta.assistant.capture

import android.app.Application
import androidx.room.Room
import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import ru.miveralta.assistant.api.model.CaptureSource

@RunWith(RobolectricTestRunner::class)
@Config(application = Application::class, sdk = [34], manifest = Config.NONE)
class CaptureDatabaseTest {
    @Test
    fun reopeningTheQueuePreservesPendingInputButDoesNotExposeItToAnotherEnrollment() = runBlocking {
        val app = RuntimeEnvironment.getApplication()
        val name = "capture-test-${UUID.randomUUID()}.db"
        val first = UUID.randomUUID().toString()
        val second = UUID.randomUUID().toString()
        val original = PendingCapture(
            UUID.randomUUID().toString(), first, CaptureSource.SHARE_FILE.name,
            "keep exactly this\n", null, Instant.now().toString(), """["application/pdf"]""",
        )
        suspend fun open(block: suspend (CaptureDao) -> Unit) {
            val db = Room.databaseBuilder(app, CaptureDatabase::class.java, name).build()
            try {
                block(db.captures())
            } finally {
                db.close()
            }
        }

        try {
            open { queue ->
                queue.insert(original)
                queue.update(first, original.id, "uploading")
            }
            open { queue ->
                assertEquals(listOf(original.id), queue.unsent(first))
                assertEquals(listOf(original.copy(state = "uploading")), queue.observe(first).first())
                assertEquals(emptyList<PendingCapture>(), queue.observe(second).first())
                assertNull(queue.get(second, original.id))
                queue.update(second, original.id, "sent", serverId = "wrong")
                assertEquals("uploading", queue.get(first, original.id)?.state)
            }
        } finally {
            app.deleteDatabase(name)
        }
    }
}
