package ru.miveralta.assistant.conversation

import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.CaptureOriginal
import ru.miveralta.assistant.api.model.CaptureSource
import ru.miveralta.assistant.api.model.CaptureStatus
import ru.miveralta.assistant.api.model.Conversation
import ru.miveralta.assistant.api.model.Message
import ru.miveralta.assistant.api.model.MessageRole
import ru.miveralta.assistant.api.model.Page
import ru.miveralta.assistant.api.model.Visibility
import ru.miveralta.assistant.session.InMemorySessionStore
import ru.miveralta.assistant.session.SessionManager
import ru.miveralta.assistant.session.StoredCredentials
import ru.miveralta.assistant.testing.FakeAuthApi
import ru.miveralta.assistant.testing.T0
import ru.miveralta.assistant.testing.session

class ConversationRepositoryTest {
    private val api = FakeAuthApi()
    private val deviceId = UUID(0, 3)
    private val sessions = SessionManager(
        api,
        InMemorySessionStore(StoredCredentials(session = session())),
        now = { T0 },
    )
    private val repository = ConversationRepository(api, sessions)

    @Test
    fun restartRestoresNewestMessagesAndCatchesUpOnlyAfterTheLastSequence() = runTest {
        val conversationId = UUID(0, 100)
        val conversation = Conversation(conversationId, T0, T0.plusSeconds(8), lastSeq = 8)
        api.currentConversationAnswer = { conversation }
        api.messagesAnswer = { id, cursor, afterSeq, _ ->
            assertEquals(conversationId, id)
            when {
                afterSeq != null -> {
                    assertEquals(8L, afterSeq)
                    Page(listOf(message(conversationId, 9)), null)
                }
                cursor == "older-than-7" ->
                    Page(listOf(message(conversationId, 6), message(conversationId, 5)), "older-than-5")
                cursor == null -> Page(
                    listOf(message(conversationId, 8), message(conversationId, 7)),
                    "older-than-7",
                )
                else -> error("Unexpected cursor request")
            }
        }

        val restored = repository.restore(deviceId)
        val caughtUp = repository.catchUp(deviceId, restored)
        val withOlderMessages = repository.loadOlder(deviceId, caughtUp)

        assertEquals(listOf(7L, 8L), restored.messages.map { it.seq })
        assertEquals(8L, restored.lastSeq)
        assertEquals("older-than-7", restored.olderCursor)
        assertEquals(listOf(7L, 8L, 9L), caughtUp.messages.map { it.seq })
        assertEquals(9L, caughtUp.lastSeq)
        assertEquals(listOf(5L, 6L, 7L, 8L, 9L), withOlderMessages.messages.map { it.seq })
        assertEquals("older-than-5", withOlderMessages.olderCursor)
        assertEquals(listOf(null, 8L, null), api.messageAfterSeqs)
    }

    @Test
    fun processingPollStopsWhenTheCollectorIsCancelled() = runTest {
        val captureId = UUID(0, 200)
        api.getCaptureAnswer = { id ->
            assertEquals(captureId, id)
            capture(captureId, CaptureStatus.PROCESSING)
        }

        val polling = backgroundScope.launch {
            repository.observeCapture(deviceId, captureId).collect()
        }
        runCurrent()
        assertEquals(listOf(captureId), api.captureRequests)

        polling.cancelAndJoin()
        advanceTimeBy(20_000)
        runCurrent()

        assertEquals(listOf(captureId), api.captureRequests)
        assertTrue(polling.isCancelled)
    }

    private fun message(conversationId: UUID, seq: Long) = Message(
        id = UUID(0, seq),
        conversationId = conversationId,
        seq = seq,
        role = MessageRole.USER,
        createdAt = T0.plusSeconds(seq),
        text = "Message $seq",
    )

    private fun capture(id: UUID, status: CaptureStatus) = Capture(
        id = id,
        conversationId = null,
        source = CaptureSource.CHAT_TEXT,
        original = CaptureOriginal("A note", null, emptyList()),
        status = status,
        visibility = Visibility.FAMILY,
        clientCreatedAt = T0,
        createdAt = T0,
        updatedAt = Instant.now(),
    )
}
