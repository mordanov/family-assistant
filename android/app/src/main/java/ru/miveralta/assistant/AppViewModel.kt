package ru.miveralta.assistant

import android.app.Application
import android.content.Intent
import android.os.Build
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import ru.miveralta.assistant.api.model.DeviceInfo
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.api.model.Interaction
import ru.miveralta.assistant.api.model.RelationshipDecision
import ru.miveralta.assistant.api.model.RelationshipSuggestion
import ru.miveralta.assistant.api.model.ResolveRequest
import ru.miveralta.assistant.api.model.SearchHit
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.conversation.ConversationSnapshot
import ru.miveralta.assistant.enrollment.EnrollmentController
import ru.miveralta.assistant.enrollment.EnrollmentState

internal data class ConversationUiState(
    val owner: UUID? = null,
    val snapshot: ConversationSnapshot? = null,
    val loading: Boolean = false,
    val unavailable: Boolean = false,
)

internal data class SearchUiState(
    val query: String = "",
    val results: List<SearchHit> = emptyList(),
    val nextCursor: String? = null,
    val loading: Boolean = false,
    val unavailable: Boolean = false,
)

internal data class InboxUiState(
    val interactions: List<Interaction> = emptyList(),
    val relationships: List<RelationshipSuggestion> = emptyList(),
    val nextRelationshipsCursor: String? = null,
    val loading: Boolean = false,
    val loadingMoreRelationships: Boolean = false,
    val unavailable: Boolean = false,
)

class AppViewModel(application: Application) : AndroidViewModel(application) {
    private val app = application as AssistantApplication
    private val store = app.store
    private val api = app.api
    private val sessions = app.sessions
    internal val captures = app.captures
    private val conversations = app.conversations
    private var controller: EnrollmentController? = null
    private var conversationJob: Job? = null
    private var searchJob: Job? = null
    private var inboxJob: Job? = null
    private var conversationOwner: UUID? = null
    private val _conversation = MutableStateFlow(ConversationUiState())
    internal val conversation: StateFlow<ConversationUiState> = _conversation.asStateFlow()
    private val _search = MutableStateFlow(SearchUiState())
    internal val search: StateFlow<SearchUiState> = _search.asStateFlow()
    private val _inbox = MutableStateFlow(InboxUiState())
    internal val inbox: StateFlow<InboxUiState> = _inbox.asStateFlow()
    internal val incomingShare = MutableStateFlow<IncomingShare?>(null)

    /** Null means the device is not enrolled; the UI shows enrollment. */
    val session: StateFlow<DeviceSession?> = sessions.session

    init {
        viewModelScope.launch {
            captures.startRecovery()
            session.collect { current ->
                val owner = current?.me?.device?.id
                if (incomingShare.value?.owner != owner) incomingShare.value = null
                captures.recover()
                if (owner != conversationOwner) {
                    conversationOwner = owner
                    conversationJob?.cancel()
                    searchJob?.cancel()
                    inboxJob?.cancel()
                    _conversation.value = ConversationUiState(owner = owner, loading = owner != null)
                    _search.value = SearchUiState()
                    _inbox.value = InboxUiState()
                    if (owner != null) restoreConversation(owner)
                }
            }
        }
        if (session.value != null) {
            // Confirms the stored session is still valid; a revoked one ends here and the
            // screen falls back to enrollment. Offline keeps the cached session.
            viewModelScope.launch { runCatching { sessions.authorized { api.me(it) } } }
        }
    }

    internal fun receiveShare(intent: Intent): Boolean {
        val owner = session.value?.me?.device?.id ?: return false
        incomingShare.value = IncomingShare(owner, intent)
        return true
    }

    internal fun refreshConversation(owner: UUID) {
        val current = _conversation.value
        if (current.owner != owner) return
        val snapshot = current.snapshot
        if (snapshot == null) {
            restoreConversation(owner)
            return
        }
        conversationJob?.cancel()
        conversationJob = viewModelScope.launch {
            try {
                _conversation.value = current.copy(loading = true, unavailable = false)
                _conversation.value = ConversationUiState(
                    owner = owner,
                    snapshot = conversations.catchUp(owner, snapshot),
                )
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                _conversation.value = current.copy(loading = false, unavailable = true)
            }
        }
    }

    internal fun loadOlderConversation(owner: UUID) {
        val current = _conversation.value
        val snapshot = current.snapshot ?: return
        if (current.owner != owner || snapshot.olderCursor == null) return
        conversationJob?.cancel()
        conversationJob = viewModelScope.launch {
            try {
                _conversation.value = current.copy(loading = true, unavailable = false)
                _conversation.value = current.copy(
                    snapshot = conversations.loadOlder(owner, snapshot),
                )
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                _conversation.value = current.copy(loading = false, unavailable = true)
            }
        }
    }

    internal fun observeCapture(owner: UUID, captureId: UUID) =
        conversations.observeCapture(owner, captureId)

    internal fun capturePollingFailed(owner: UUID) {
        if (_conversation.value.owner == owner) {
            _conversation.value = _conversation.value.copy(unavailable = true)
        }
    }

    internal suspend fun resolveInteraction(
        owner: UUID,
        interactionId: UUID,
        idempotencyKey: UUID,
        request: ResolveRequest,
    ) {
        try {
            sessions.authorized(owner) {
                api.resolveInteraction(it, interactionId, idempotencyKey, request)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            refreshConversation(owner)
            refreshInbox(owner)
            throw e
        }
        refreshConversation(owner)
        refreshInbox(owner)
    }

    internal fun refreshInbox(owner: UUID) {
        inboxJob?.cancel()
        val current = _inbox.value
        _inbox.value = current.copy(loading = true, unavailable = false)
        inboxJob = viewModelScope.launch {
            try {
                val interactions = sessions.authorized(owner) {
                    api.interactions(it, status = "pending", limit = 50)
                }
                val relationshipPage = sessions.authorized(owner) {
                    api.relationshipSuggestions(it, status = "pending", limit = 50)
                }
                _inbox.value = InboxUiState(
                    interactions = interactions.items,
                    relationships = relationshipPage.items,
                    nextRelationshipsCursor = relationshipPage.nextCursor,
                )
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                _inbox.value = current.copy(loading = false, unavailable = true)
            }
        }
    }

    internal fun loadMoreRelationships(owner: UUID) {
        val current = _inbox.value
        val cursor = current.nextRelationshipsCursor ?: return
        if (current.loading || current.loadingMoreRelationships) return
        inboxJob?.cancel()
        _inbox.value = current.copy(loadingMoreRelationships = true, unavailable = false)
        inboxJob = viewModelScope.launch {
            try {
                val page = sessions.authorized(owner) {
                    api.relationshipSuggestions(it, status = "pending", limit = 50, cursor = cursor)
                }
                _inbox.value = _inbox.value.copy(
                    relationships = (_inbox.value.relationships + page.items)
                        .distinctBy(RelationshipSuggestion::id),
                    nextRelationshipsCursor = page.nextCursor,
                    loadingMoreRelationships = false,
                )
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                _inbox.value = _inbox.value.copy(
                    loadingMoreRelationships = false,
                    unavailable = true,
                )
            }
        }
    }

    internal suspend fun resolveRelationship(
        owner: UUID,
        relationshipId: UUID,
        decision: RelationshipDecision,
    ) {
        sessions.authorized(owner) { api.resolveRelationship(it, relationshipId, decision) }
        refreshInbox(owner)
    }

    internal suspend fun undoRelationship(owner: UUID, relationshipId: UUID) {
        sessions.authorized(owner) { api.undoRelationship(it, relationshipId) }
        refreshInbox(owner)
    }

    internal fun search(owner: UUID, query: String, cursor: String? = null) {
        if (query.isBlank()) return
        searchJob?.cancel()
        val current = _search.value
        val existing = if (cursor == null) emptyList() else current.results
        _search.value = SearchUiState(
            query = query,
            results = existing,
            loading = true,
        )
        searchJob = viewModelScope.launch {
            try {
                val page = sessions.authorized(owner) {
                    api.search(it, q = query, limit = 20, cursor = cursor)
                }
                _search.value = SearchUiState(
                    query = query,
                    results = (existing + page.items).distinctBy(SearchHit::captureId),
                    nextCursor = page.nextCursor,
                )
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                _search.value = _search.value.copy(loading = false, unavailable = true)
            }
        }
    }

    internal suspend fun getCapture(owner: UUID, captureId: UUID): Capture =
        sessions.authorized(owner) { api.getCapture(it, captureId) }

    private fun restoreConversation(owner: UUID) {
        conversationJob = viewModelScope.launch {
            try {
                _conversation.value = ConversationUiState(owner = owner, loading = true)
                _conversation.value = ConversationUiState(
                    owner = owner,
                    snapshot = conversations.restore(owner),
                )
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                _conversation.value = ConversationUiState(owner = owner, unavailable = true)
            }
        }
    }

    /** The current enrollment flow; a fresh one after the previous flow ended in a session. */
    fun enrollment(): EnrollmentController {
        controller?.takeIf { it.state.value != EnrollmentState.Approved }?.let { return it }
        return EnrollmentController(api, store, sessions, deviceInfo(), viewModelScope)
            .also { controller = it }
    }

    internal class IncomingShare(val owner: UUID, val intent: Intent)

    fun logout() {
        viewModelScope.launch { sessions.logout() }
    }

    private fun deviceInfo() = DeviceInfo(
        name = "${Build.MANUFACTURER} ${Build.MODEL}".trim().take(80).ifEmpty { "Android" },
        platform = "android",
        osVersion = "Android ${Build.VERSION.RELEASE}".take(32),
        appVersion = BuildConfig.VERSION_NAME.take(32),
    )
}
