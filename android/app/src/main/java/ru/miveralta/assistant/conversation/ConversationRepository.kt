package ru.miveralta.assistant.conversation

import java.util.UUID
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import ru.miveralta.assistant.api.AuthApi
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.CaptureStatus
import ru.miveralta.assistant.api.model.Conversation
import ru.miveralta.assistant.api.model.Message
import ru.miveralta.assistant.session.SessionManager

internal data class ConversationSnapshot(
    val conversation: Conversation,
    val messages: List<Message>,
    val lastSeq: Long,
    val olderCursor: String?,
)

internal class ConversationRepository(
    private val api: AuthApi,
    private val sessions: SessionManager,
) {
    suspend fun restore(owner: UUID): ConversationSnapshot {
        val conversation = sessions.authorized(owner) { api.currentConversation(it) }
        val page = sessions.authorized(owner) {
            api.messages(it, conversation.id, limit = PAGE_SIZE)
        }
        val messages = page.items.asReversed()
        return ConversationSnapshot(
            conversation = conversation,
            messages = messages,
            lastSeq = messages.maxOfOrNull(Message::seq) ?: conversation.lastSeq,
            olderCursor = page.nextCursor,
        )
    }

    suspend fun catchUp(owner: UUID, snapshot: ConversationSnapshot): ConversationSnapshot {
        val page = sessions.authorized(owner) {
            api.messages(it, snapshot.conversation.id, afterSeq = snapshot.lastSeq, limit = PAGE_SIZE)
        }
        val messages = (snapshot.messages + page.items)
            .distinctBy(Message::id)
            .sortedBy(Message::seq)
        val lastSeq = maxOf(snapshot.lastSeq, messages.maxOfOrNull(Message::seq) ?: snapshot.lastSeq)
        return snapshot.copy(
            conversation = snapshot.conversation.copy(lastSeq = lastSeq),
            messages = messages,
            lastSeq = lastSeq,
        )
    }

    suspend fun loadOlder(owner: UUID, snapshot: ConversationSnapshot): ConversationSnapshot {
        val cursor = snapshot.olderCursor ?: return snapshot
        val page = sessions.authorized(owner) {
            api.messages(it, snapshot.conversation.id, cursor = cursor, limit = PAGE_SIZE)
        }
        return snapshot.copy(
            messages = (page.items.asReversed() + snapshot.messages)
                .distinctBy(Message::id)
                .sortedBy(Message::seq),
            olderCursor = page.nextCursor,
        )
    }

    fun observeCapture(owner: UUID, captureId: UUID): Flow<Capture> = flow {
        repeat(CAPTURE_POLL_ATTEMPTS) {
            val capture = sessions.authorized(owner) { api.getCapture(it, captureId) }
            emit(capture)
            if (capture.status !in PROCESSING_STATUSES) return@flow
            delay(CAPTURE_POLL_INTERVAL_MILLIS)
        }
    }

    private companion object {
        const val PAGE_SIZE = 50
        const val CAPTURE_POLL_ATTEMPTS = 5
        const val CAPTURE_POLL_INTERVAL_MILLIS = 2_000L
        val PROCESSING_STATUSES = setOf(CaptureStatus.RECEIVED, CaptureStatus.PROCESSING)
    }
}
