package ru.miveralta.assistant

import android.app.Application
import android.content.Intent
import android.os.Build
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import java.io.IOException
import java.time.OffsetDateTime
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import ru.miveralta.assistant.api.model.DeviceInfo
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.api.model.Interaction
import ru.miveralta.assistant.api.model.RelationshipDecision
import ru.miveralta.assistant.api.model.RelationshipSuggestion
import ru.miveralta.assistant.api.model.ResolveRequest
import ru.miveralta.assistant.api.model.SearchHit
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.AuthApi
import ru.miveralta.assistant.api.ApiException
import ru.miveralta.assistant.api.model.KitchenRecipeRef
import ru.miveralta.assistant.api.model.NotificationHistoryItem
import ru.miveralta.assistant.api.model.NotificationPreferences
import ru.miveralta.assistant.api.model.PushDeviceRegistration
import ru.miveralta.assistant.api.model.Reminder
import ru.miveralta.assistant.api.model.ReminderAction
import ru.miveralta.assistant.api.model.RecipeDraft
import ru.miveralta.assistant.api.model.KitchenRecipeDetails
import ru.miveralta.assistant.api.model.RecipePayload
import ru.miveralta.assistant.api.model.FamilyMember
import ru.miveralta.assistant.api.model.GoogleCalendar
import ru.miveralta.assistant.api.model.GoogleCalendarActionCreate
import ru.miveralta.assistant.api.model.GoogleCalendarActionStatus
import ru.miveralta.assistant.api.model.GoogleCalendarPermissions
import ru.miveralta.assistant.api.model.GoogleConnectionDetail
import ru.miveralta.assistant.api.model.GoogleConnectionStatus
import ru.miveralta.assistant.api.model.MovieCategory
import ru.miveralta.assistant.api.model.MovieConfirmation
import ru.miveralta.assistant.api.model.MovieSafeAddRequest
import ru.miveralta.assistant.api.model.MovieSearchResult
import ru.miveralta.assistant.api.model.TMDBCandidate
import ru.miveralta.assistant.api.model.Idea
import ru.miveralta.assistant.api.model.IdeaCreate
import ru.miveralta.assistant.api.model.IdeaPatch
import ru.miveralta.assistant.api.model.Page
import ru.miveralta.assistant.api.model.PrivacyOperation
import ru.miveralta.assistant.api.model.PrivacyRequestCreate
import ru.miveralta.assistant.api.model.PrivacyRequestStatus
import ru.miveralta.assistant.api.model.PreparationItemPatch
import ru.miveralta.assistant.api.model.ShoppingItemCreate
import ru.miveralta.assistant.api.model.ShoppingItemPatch
import ru.miveralta.assistant.api.model.ShoppingList
import ru.miveralta.assistant.api.model.Task
import ru.miveralta.assistant.api.model.TaskCreate
import ru.miveralta.assistant.api.model.TaskPatch
import ru.miveralta.assistant.api.model.Trip
import ru.miveralta.assistant.api.model.TripCreate
import ru.miveralta.assistant.api.model.TripDateChange
import ru.miveralta.assistant.api.model.TripPatch
import ru.miveralta.assistant.conversation.ConversationSnapshot
import ru.miveralta.assistant.enrollment.EnrollmentController
import ru.miveralta.assistant.enrollment.EnrollmentState
import ru.miveralta.assistant.session.SessionManager
import ru.miveralta.assistant.session.SessionEndedException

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

internal enum class DomainLoadState { EMPTY, LOADING, LOADED, UNAVAILABLE }

internal data class DomainListUiState<T>(
    val owner: UUID? = null,
    val items: List<T> = emptyList(),
    val nextCursor: String? = null,
    val loadState: DomainLoadState = DomainLoadState.EMPTY,
    val error: String? = null,
    val loadingMore: Boolean = false,
)

internal data class ShoppingUiState(
    val owner: UUID? = null,
    val list: ShoppingList? = null,
    val loadState: DomainLoadState = DomainLoadState.EMPTY,
    val error: String? = null,
    val loadingMore: Boolean = false,
)

internal data class NotificationUiState(
    val owner: UUID? = null,
    val reminders: List<Reminder> = emptyList(),
    val history: List<NotificationHistoryItem> = emptyList(),
    val preferences: NotificationPreferences? = null,
    val targetNotificationId: UUID? = null,
    val historyLoaded: Boolean = false,
    val loading: Boolean = false,
    val error: String? = null,
)

internal enum class NotificationTargetStatus { NONE, LOADING, FOUND, NOT_FOUND }

internal data class NotificationOpenEvent(val notificationId: UUID, val sequence: Long)

internal class NotificationOpenEvents {
    private var sequence = 0L

    fun next(notificationId: UUID) = NotificationOpenEvent(notificationId, ++sequence)
}

internal fun notificationTargetStatus(
    targetId: UUID?,
    history: List<NotificationHistoryItem>,
    loading: Boolean,
    loaded: Boolean = !loading,
): NotificationTargetStatus = when {
    targetId == null -> NotificationTargetStatus.NONE
    loading || !loaded -> NotificationTargetStatus.LOADING
    history.any { it.notificationId == targetId } -> NotificationTargetStatus.FOUND
    else -> NotificationTargetStatus.NOT_FOUND
}

internal data class RecipeUiState(
    val owner: UUID? = null,
    val drafts: List<RecipeDraft> = emptyList(),
    val currentKitchenRecipes: Map<UUID, KitchenRecipeDetails> = emptyMap(),
    val refreshFailedDrafts: Set<UUID> = emptySet(),
    val refreshingDrafts: Set<UUID> = emptySet(),
    val query: String = "",
    val results: List<KitchenRecipeRef> = emptyList(),
    val loading: Boolean = false,
    val error: String? = null,
)

internal data class MovieUiState(
    val owner: UUID? = null,
    val query: String = "",
    val results: List<MovieSearchResult> = emptyList(),
    val selected: TMDBCandidate? = null,
    val category: MovieCategory = MovieCategory.FAMILY_MOVIE,
    val confirmation: MovieConfirmation? = null,
    val stageKey: UUID? = null,
    val loading: Boolean = false,
    val saving: Boolean = false,
    val error: String? = null,
)

internal fun notificationIdFromIntent(action: String?, uri: Uri?): UUID? {
    if (action != Intent.ACTION_VIEW || uri?.scheme != "miveralta" || uri.host != "notification") {
        return null
    }
    return uri.pathSegments.lastOrNull()?.let { runCatching { UUID.fromString(it) }.getOrNull() }
}

/** In-memory screen state for member-scoped domains; the server remains authoritative. */
internal class FamilyDomainState(
    private val scope: CoroutineScope,
    private val api: AuthApi,
    private val sessions: SessionManager,
) {
    private var owner: UUID? = null
    private var ideasJob: Job? = null
    private var tripsJob: Job? = null
    private var tasksJob: Job? = null
    private var shoppingJob: Job? = null
    private var membersJob: Job? = null
    private var ideasQuery: String? = null
    private var tripsQuery: String? = null

    private val _ideas = MutableStateFlow(DomainListUiState<Idea>())
    val ideas: StateFlow<DomainListUiState<Idea>> = _ideas.asStateFlow()
    private val _trips = MutableStateFlow(DomainListUiState<Trip>())
    val trips: StateFlow<DomainListUiState<Trip>> = _trips.asStateFlow()
    private val _tasks = MutableStateFlow(DomainListUiState<Task>())
    val tasks: StateFlow<DomainListUiState<Task>> = _tasks.asStateFlow()
    private val _shopping = MutableStateFlow(ShoppingUiState())
    val shopping: StateFlow<ShoppingUiState> = _shopping.asStateFlow()
    private val _familyMembers = MutableStateFlow(DomainListUiState<FamilyMember>())
    val familyMembers: StateFlow<DomainListUiState<FamilyMember>> = _familyMembers.asStateFlow()

    fun changeOwner(newOwner: UUID?) {
        if (owner == newOwner) return
        owner = newOwner
        ideasQuery = null
        tripsQuery = null
        ideasJob?.cancel()
        tripsJob?.cancel()
        tasksJob?.cancel()
        shoppingJob?.cancel()
        membersJob?.cancel()
        _ideas.value = DomainListUiState(owner = newOwner)
        _trips.value = DomainListUiState(owner = newOwner)
        _tasks.value = DomainListUiState(owner = newOwner)
        _shopping.value = ShoppingUiState(owner = newOwner)
        _familyMembers.value = DomainListUiState(owner = newOwner)
    }

    fun refreshIdeas(
        owner: UUID,
        preserveError: Boolean = false,
        query: String? = ideasQuery,
    ) {
        ideasQuery = query
        ideasJob = loadPage(owner, _ideas, ideasJob, preserveError) { token, cursor ->
            api.ideas(token, cursor = cursor, query = query)
        }
    }

    fun loadMoreIdeas(owner: UUID) {
        ideasJob = loadMorePage(owner, _ideas, ideasJob) { token, cursor ->
            api.ideas(token, cursor = cursor, query = ideasQuery)
        }
    }

    fun refreshTrips(
        owner: UUID,
        preserveError: Boolean = false,
        query: String? = tripsQuery,
    ) {
        tripsQuery = query
        tripsJob = loadPage(owner, _trips, tripsJob, preserveError) { token, cursor ->
            api.trips(token, cursor = cursor, query = query)
        }
    }

    fun loadMoreTrips(owner: UUID) {
        tripsJob = loadMorePage(owner, _trips, tripsJob) { token, cursor ->
            api.trips(token, cursor = cursor, query = tripsQuery)
        }
    }

    fun refreshTasks(owner: UUID, preserveError: Boolean = false) {
        tasksJob = loadPage(owner, _tasks, tasksJob, preserveError) { token, cursor ->
            api.tasks(token, cursor = cursor)
        }
    }

    fun loadMoreTasks(owner: UUID) {
        tasksJob = loadMorePage(owner, _tasks, tasksJob) { token, cursor ->
            api.tasks(token, cursor = cursor)
        }
    }

    fun refreshShopping(owner: UUID, preserveError: Boolean = false) {
        if (owner != this.owner) return
        shoppingJob?.cancel()
        _shopping.value = _shopping.value.copy(
            loadState = DomainLoadState.LOADING,
            error = if (preserveError) _shopping.value.error else null,
        )
        shoppingJob = scope.launch {
            try {
                val list = sessions.authorized(owner) { api.shoppingList(it) }
                if (owner == this@FamilyDomainState.owner) {
                    _shopping.value = _shopping.value.copy(
                        list = list,
                        loadState = if (list.items.isEmpty()) {
                            DomainLoadState.EMPTY
                        } else {
                            DomainLoadState.LOADED
                        },
                        error = if (preserveError) _shopping.value.error else null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (owner == this@FamilyDomainState.owner) {
                    _shopping.value = _shopping.value.copy(
                        loadState = DomainLoadState.UNAVAILABLE,
                        error = if (preserveError) _shopping.value.error ?: errorText(e) else errorText(e),
                    )
                }
            }
        }
    }

    fun loadMoreShopping(owner: UUID) {
        if (owner != this.owner) return
        val cursor = _shopping.value.list?.nextCursor ?: return
        shoppingJob?.cancel()
        _shopping.value = _shopping.value.copy(loadingMore = true, error = null)
        shoppingJob = scope.launch {
            try {
                val nextPage = sessions.authorized(owner) { api.shoppingList(it, cursor) }
                if (owner == this@FamilyDomainState.owner) {
                    val current = _shopping.value.list
                    val combined = current?.copy(
                        items = current.items + nextPage.items,
                        nextCursor = nextPage.nextCursor,
                    )
                    _shopping.value = _shopping.value.copy(
                        list = combined,
                        loadState = if (combined?.items.isNullOrEmpty()) {
                            DomainLoadState.EMPTY
                        } else {
                            DomainLoadState.LOADED
                        },
                        error = null,
                        loadingMore = false,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (owner == this@FamilyDomainState.owner) {
                    _shopping.value = _shopping.value.copy(
                        error = errorText(e),
                        loadingMore = false,
                    )
                }
            }
        }
    }

    fun refreshFamilyMembers(owner: UUID, preserveError: Boolean = false) {
        membersJob = loadList(owner, _familyMembers, membersJob, preserveError) { token ->
            api.familyMembers(token)
        }
    }

    suspend fun getIdea(owner: UUID, ideaId: UUID) =
        sessions.authorized(owner) { api.getIdea(it, ideaId) }

    suspend fun getTrip(owner: UUID, tripId: UUID) =
        sessions.authorized(owner) { api.getTrip(it, tripId) }

    suspend fun getTask(owner: UUID, taskId: UUID) =
        sessions.authorized(owner) { api.getTask(it, taskId) }

    suspend fun tripDateHistory(owner: UUID, tripId: UUID): List<TripDateChange> =
        sessions.authorized(owner) { api.tripDateHistory(it, tripId) }

    suspend fun createIdea(owner: UUID, key: UUID, body: IdeaCreate) = mutate(
        owner,
        { _ideas.value = _ideas.value.copy(error = it) },
        { keepError -> refreshIdeas(owner, keepError) },
    ) { api.createIdea(it, key, body) }

    suspend fun updateIdea(owner: UUID, ideaId: UUID, body: IdeaPatch) = mutate(
        owner,
        { _ideas.value = _ideas.value.copy(error = it) },
        { keepError -> refreshIdeas(owner, keepError) },
    ) { api.updateIdea(it, ideaId, body) }

    suspend fun archiveIdea(owner: UUID, ideaId: UUID) = mutate(
        owner,
        { _ideas.value = _ideas.value.copy(error = it) },
        { keepError -> refreshIdeas(owner, keepError) },
    ) { api.archiveIdea(it, ideaId) }

    suspend fun createTrip(owner: UUID, key: UUID, body: TripCreate) = mutate(
        owner,
        { _trips.value = _trips.value.copy(error = it) },
        { keepError -> refreshTrips(owner, keepError) },
    ) { api.createTrip(it, key, body) }

    suspend fun updateTrip(owner: UUID, tripId: UUID, body: TripPatch) = mutate(
        owner,
        { _trips.value = _trips.value.copy(error = it) },
        { keepError -> refreshTrips(owner, keepError) },
    ) { api.updateTrip(it, tripId, body) }

    suspend fun updateTripPreparationItem(
        owner: UUID,
        tripId: UUID,
        itemId: UUID,
        body: PreparationItemPatch,
    ) = mutate(
        owner,
        { _trips.value = _trips.value.copy(error = it) },
        { keepError -> refreshTrips(owner, keepError) },
    ) { api.updateTripPreparationItem(it, tripId, itemId, body) }

    suspend fun archiveTrip(owner: UUID, tripId: UUID) = mutate(
        owner,
        { _trips.value = _trips.value.copy(error = it) },
        { keepError -> refreshTrips(owner, keepError) },
    ) { api.archiveTrip(it, tripId) }

    suspend fun createTask(owner: UUID, key: UUID, body: TaskCreate) = mutate(
        owner,
        { _tasks.value = _tasks.value.copy(error = it) },
        { keepError -> refreshTasks(owner, keepError) },
    ) { api.createTask(it, key, body) }

    suspend fun updateTask(owner: UUID, taskId: UUID, body: TaskPatch) = mutate(
        owner,
        { _tasks.value = _tasks.value.copy(error = it) },
        { keepError -> refreshTasks(owner, keepError) },
    ) { api.updateTask(it, taskId, body) }

    suspend fun cancelTask(owner: UUID, taskId: UUID) = mutate(
        owner,
        { _tasks.value = _tasks.value.copy(error = it) },
        { keepError -> refreshTasks(owner, keepError) },
    ) { api.cancelTask(it, taskId) }

    suspend fun addShoppingItem(owner: UUID, key: UUID, body: ShoppingItemCreate) = mutate(
        owner,
        { _shopping.value = _shopping.value.copy(error = it) },
        { keepError -> refreshShopping(owner, keepError) },
    ) { api.addShoppingItem(it, key, body) }

    suspend fun updateShoppingItem(owner: UUID, itemId: UUID, body: ShoppingItemPatch) = mutate(
        owner,
        { _shopping.value = _shopping.value.copy(error = it) },
        { keepError -> refreshShopping(owner, keepError) },
    ) { api.updateShoppingItem(it, itemId, body) }

    suspend fun purchaseShoppingItem(owner: UUID, itemId: UUID) = mutate(
        owner,
        { _shopping.value = _shopping.value.copy(error = it) },
        { keepError -> refreshShopping(owner, keepError) },
    ) { api.purchaseShoppingItem(it, itemId) }

    suspend fun undoShoppingPurchase(owner: UUID, itemId: UUID) = mutate(
        owner,
        { _shopping.value = _shopping.value.copy(error = it) },
        { keepError -> refreshShopping(owner, keepError) },
    ) { api.undoShoppingPurchase(it, itemId) }

    suspend fun removeShoppingItem(owner: UUID, itemId: UUID) = mutate(
        owner,
        { _shopping.value = _shopping.value.copy(error = it) },
        { keepError -> refreshShopping(owner, keepError) },
    ) { api.removeShoppingItem(it, itemId) }

    private fun <T> loadList(
        owner: UUID,
        state: MutableStateFlow<DomainListUiState<T>>,
        previousJob: Job?,
        preserveError: Boolean,
        request: suspend (String) -> List<T>,
    ): Job? {
        if (owner != this.owner) return previousJob
        previousJob?.cancel()
        state.value = state.value.copy(
            loadState = DomainLoadState.LOADING,
            error = if (preserveError) state.value.error else null,
        )
        return scope.launch {
            try {
                val items = sessions.authorized(owner) { request(it) }
                if (owner == this@FamilyDomainState.owner) {
                    state.value = state.value.copy(
                        items = items,
                        loadState = if (items.isEmpty()) DomainLoadState.EMPTY else DomainLoadState.LOADED,
                        error = if (preserveError) state.value.error else null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (owner == this@FamilyDomainState.owner) {
                    state.value = state.value.copy(
                        loadState = DomainLoadState.UNAVAILABLE,
                        error = if (preserveError) state.value.error ?: errorText(e) else errorText(e),
                    )
                }
            }
        }
    }

    private fun <T> loadPage(
        owner: UUID,
        state: MutableStateFlow<DomainListUiState<T>>,
        previousJob: Job?,
        preserveError: Boolean,
        request: suspend (String, String?) -> Page<T>,
    ): Job? {
        if (owner != this.owner) return previousJob
        previousJob?.cancel()
        state.value = state.value.copy(
            loadState = DomainLoadState.LOADING,
            nextCursor = null,
            loadingMore = false,
            error = if (preserveError) state.value.error else null,
        )
        return scope.launch {
            try {
                val page = sessions.authorized(owner) { request(it, null) }
                if (owner == this@FamilyDomainState.owner) {
                    state.value = state.value.copy(
                        items = page.items,
                        nextCursor = page.nextCursor,
                        loadState = if (page.items.isEmpty()) {
                            DomainLoadState.EMPTY
                        } else {
                            DomainLoadState.LOADED
                        },
                        loadingMore = false,
                        error = if (preserveError) state.value.error else null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (owner == this@FamilyDomainState.owner) {
                    state.value = state.value.copy(
                        loadState = DomainLoadState.UNAVAILABLE,
                        error = if (preserveError) state.value.error ?: errorText(e) else errorText(e),
                    )
                }
            }
        }
    }

    private fun <T> loadMorePage(
        owner: UUID,
        state: MutableStateFlow<DomainListUiState<T>>,
        previousJob: Job?,
        request: suspend (String, String) -> Page<T>,
    ): Job? {
        val cursor = state.value.nextCursor ?: return previousJob
        if (owner != this.owner || state.value.loadingMore) return previousJob
        previousJob?.cancel()
        state.value = state.value.copy(loadingMore = true, error = null)
        return scope.launch {
            try {
                val page = sessions.authorized(owner) { request(it, cursor) }
                if (owner == this@FamilyDomainState.owner) {
                    state.value = state.value.copy(
                        items = state.value.items + page.items,
                        nextCursor = page.nextCursor,
                        loadState = if (state.value.items.isEmpty() && page.items.isEmpty()) {
                            DomainLoadState.EMPTY
                        } else {
                            DomainLoadState.LOADED
                        },
                        loadingMore = false,
                        error = null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (owner == this@FamilyDomainState.owner) {
                    state.value = state.value.copy(error = errorText(e), loadingMore = false)
                }
            }
        }
    }

    private suspend fun <T> mutate(
        owner: UUID,
        setError: (String?) -> Unit,
        refresh: (Boolean) -> Unit,
        request: suspend (String) -> T,
    ): T {
        try {
            val result = sessions.authorized(owner, request)
            if (owner == this.owner) refresh(false)
            return result
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (owner == this.owner) {
                setError(errorText(e))
                refresh(true)
            }
            throw e
        }
    }

    private fun errorText(error: Exception) = error.message ?: error.javaClass.simpleName
}

class AppViewModel(application: Application) : AndroidViewModel(application) {
    private val app = application as AssistantApplication
    private val store = app.store
    private val api = app.api
    private val sessions = app.sessions
    private val privacyStore = PrivacyRequestStore(application)
    internal val domainState = FamilyDomainState(viewModelScope, api, sessions)
    internal val captures = app.captures
    private val conversations = app.conversations
    private var controller: EnrollmentController? = null
    private var conversationJob: Job? = null
    private var searchJob: Job? = null
    private var inboxJob: Job? = null
    private var notificationJob: Job? = null
    private var recipeJob: Job? = null
    private var privacyJob: Job? = null
    private var googleIntegrationJob: Job? = null
    private var googleOAuthRedemptionJob: Job? = null
    private var calendarEventsJob: Job? = null
    private var conversationOwner: UUID? = null
    private val _conversation = MutableStateFlow(ConversationUiState())
    internal val conversation: StateFlow<ConversationUiState> = _conversation.asStateFlow()
    private val _search = MutableStateFlow(SearchUiState())
    internal val search: StateFlow<SearchUiState> = _search.asStateFlow()
    private val _inbox = MutableStateFlow(InboxUiState())
    internal val inbox: StateFlow<InboxUiState> = _inbox.asStateFlow()
    private val _notifications = MutableStateFlow(NotificationUiState())
    internal val notifications: StateFlow<NotificationUiState> = _notifications.asStateFlow()
    private val _recipes = MutableStateFlow(RecipeUiState())
    internal val recipes: StateFlow<RecipeUiState> = _recipes.asStateFlow()
    private val _privacy = MutableStateFlow(
        privacyState(sessions.session.value?.me?.device?.id),
    )
    internal val privacy: StateFlow<PrivacyUiState> = _privacy.asStateFlow()
    private val _movies = MutableStateFlow(MovieUiState())
    internal val movies: StateFlow<MovieUiState> = _movies.asStateFlow()
    private val _googleIntegration = MutableStateFlow(GoogleIntegrationUiState())
    internal val googleIntegration: StateFlow<GoogleIntegrationUiState> = _googleIntegration.asStateFlow()
    private val _googleCalendarActions = MutableStateFlow(GoogleCalendarActionsUiState())
    internal val googleCalendarActions: StateFlow<GoogleCalendarActionsUiState> =
        _googleCalendarActions.asStateFlow()
    private var googleCallbackSequence = 0L
    private val _googleOAuthNavigationEvent = MutableStateFlow(GoogleOAuthNavigationEvent(null))
    internal val googleOAuthNavigationEvent: StateFlow<GoogleOAuthNavigationEvent> =
        _googleOAuthNavigationEvent.asStateFlow()
    private val notificationOpenEvents = NotificationOpenEvents()
    private val _notificationOpenEvent = MutableStateFlow<NotificationOpenEvent?>(null)
    internal val notificationOpenEvent: StateFlow<NotificationOpenEvent?> =
        _notificationOpenEvent.asStateFlow()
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
                    if (conversationOwner != null) _notificationOpenEvent.value = null
                    conversationOwner = owner
                    conversationJob?.cancel()
                    searchJob?.cancel()
                    inboxJob?.cancel()
                    notificationJob?.cancel()
                    recipeJob?.cancel()
                    privacyJob?.cancel()
                    domainState.changeOwner(owner)
                    _conversation.value = ConversationUiState(owner = owner, loading = owner != null)
                    _search.value = SearchUiState()
                    _inbox.value = InboxUiState()
                    _notifications.value = NotificationUiState(owner = owner)
                    _recipes.value = RecipeUiState(owner = owner)
                    _privacy.value = privacyState(owner)
                    _movies.value = MovieUiState(owner = owner)
                    googleIntegrationJob?.cancel()
                    calendarEventsJob?.cancel()
                    _googleCalendarActions.value = GoogleCalendarActionsUiState(owner = owner)
                    val callbackForOwner = _googleOAuthNavigationEvent.value.let {
                        it.owner == owner && it.sequence > 0
                    }
                    if (!callbackForOwner) {
                        googleOAuthRedemptionJob?.cancel()
                        _googleIntegration.value = GoogleIntegrationUiState(owner = owner)
                    }
                    if (owner == null) {
                        googleCallbackSequence = 0
                        _googleOAuthNavigationEvent.value = GoogleOAuthNavigationEvent(null)
                    }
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

    internal fun receiveNotification(intent: Intent): Boolean {
        val notificationId = notificationIdFromIntent(intent.action, intent.data)
        _notificationOpenEvent.value = notificationId?.let(notificationOpenEvents::next)
        return notificationId != null
    }

    internal fun receiveGoogleOAuth(intent: Intent): Boolean {
        val callback = consumeGoogleOAuthCallbackFromIntent(intent) ?: return false
        val owner = session.value?.me?.device?.id
        _googleOAuthNavigationEvent.value = GoogleOAuthNavigationEvent(owner, ++googleCallbackSequence)
        googleIntegrationJob?.cancel()
        googleOAuthRedemptionJob?.cancel()
        val current = _googleIntegration.value.takeIf { it.owner == owner }
            ?: GoogleIntegrationUiState(owner = owner)
        if (callback == GoogleOAuthCallback.Failure) {
            _googleIntegration.value = current.copy(
                loading = false,
                error = GoogleIntegrationError.AUTHORIZATION_FAILED,
                notice = null,
            )
            return true
        }
        if (owner == null) {
            _googleIntegration.value = GoogleIntegrationUiState(
                error = GoogleIntegrationError.SESSION_REQUIRED,
            )
            return true
        }
        val code = (callback as GoogleOAuthCallback.Completion).code
        _googleIntegration.value = current.copy(owner = owner, loading = true, error = null, notice = null)
        googleOAuthRedemptionJob = viewModelScope.launch {
            try {
                val connection = sessions.authorized(owner) { api.redeemGoogleCallback(it, code) }
                if (session.value?.me?.device?.id == owner) {
                    loadGoogleIntegration(owner, GoogleIntegrationNotice.CONNECTED, connection)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_googleIntegration.value.owner == owner) {
                    _googleIntegration.value = _googleIntegration.value.copy(
                        loading = false,
                        error = googleCallbackError(e),
                    )
                }
            }
        }
        return true
    }

    internal fun refreshPrivacy(owner: UUID) {
        if (session.value?.me?.device?.id != owner) return
        if (_privacy.value.owner != owner) {
            privacyJob?.cancel()
            _privacy.value = privacyState(owner)
        }
        val current = _privacy.value
        if (current.loading || current.busy || current.deletionConfirmed != null) return

        _privacy.value = current.copy(loading = true, error = null)
        privacyJob = viewModelScope.launch {
            try {
                val (usage, exportRequest, deletionRequest) = sessions.authorized(owner) { token ->
                    val usage = api.privacyUsage(token)
                    val exportId = current.exportRequest?.id ?: current.exportRequestId
                    val deletionId = current.deletionRequest?.id ?: current.deletionRequestId
                    val export = exportId?.let { api.privacyRequest(token, it) }
                        ?: current.exportRequest
                    val deletion = deletionId?.let { api.privacyRequest(token, it) }
                        ?: current.deletionRequest
                    Triple(usage, export, deletion)
                }
                if (_privacy.value.owner == owner) {
                    _privacy.value = _privacy.value.copy(
                        usage = usage,
                        exportRequest = exportRequest,
                        deletionRequest = deletionRequest,
                        exportRequestId = exportRequest?.id ?: current.exportRequestId,
                        deletionRequestId = deletionRequest?.id ?: current.deletionRequestId,
                        loading = false,
                        error = null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_privacy.value.owner == owner) {
                    _privacy.value = _privacy.value.copy(
                        loading = false,
                        error = privacyError(e),
                    )
                }
            }
        }
    }

    internal fun requestPrivacyExport(owner: UUID) =
        createPrivacyRequest(owner, PrivacyOperation.EXPORT)

    internal fun requestPrivacyDeletion(owner: UUID) =
        createPrivacyRequest(owner, PrivacyOperation.DELETE)

    private fun createPrivacyRequest(owner: UUID, operation: PrivacyOperation) {
        if (session.value?.me?.device?.id != owner) return
        val current = _privacy.value.takeIf { it.owner == owner } ?: return
        if (current.loading || current.busy || current.deletionConfirmed != null) return
        if (operation == PrivacyOperation.EXPORT &&
            (current.exportRequest?.status == PrivacyRequestStatus.PENDING ||
                current.exportRequest?.status == PrivacyRequestStatus.PROCESSING)
        ) return
        val deletionRetryable = current.deletionRequest?.status == PrivacyRequestStatus.EXPIRED ||
            current.deletionRequest?.status == PrivacyRequestStatus.FAILED
        if (operation == PrivacyOperation.DELETE && !deletionRetryable &&
            (current.deletionRequest != null || current.deletionRequestId != null)
        ) return
        if (operation == PrivacyOperation.EXPORT &&
            current.exportRequest == null && current.exportRequestId != null
        ) return

        val key = if (operation == PrivacyOperation.EXPORT) {
            current.exportIdempotencyKey ?: UUID.randomUUID()
        } else {
            current.deletionIdempotencyKey ?: UUID.randomUUID()
        }
        val pending = current.copy(
            busy = true,
            error = null,
            deletionRequest = if (operation == PrivacyOperation.DELETE && deletionRetryable) null
                else current.deletionRequest,
            deletionRequestId = if (operation == PrivacyOperation.DELETE && deletionRetryable) null
                else current.deletionRequestId,
            exportIdempotencyKey = if (operation == PrivacyOperation.EXPORT) key else current.exportIdempotencyKey,
            deletionIdempotencyKey = if (operation == PrivacyOperation.DELETE) key else current.deletionIdempotencyKey,
        )
        _privacy.value = pending
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) {
                    privacyStore.save(owner, pending.savedPrivacyRequests())
                }
                val request = sessions.authorized(owner) {
                    api.createPrivacyRequest(it, key, PrivacyRequestCreate(operation = operation))
                }
                if (_privacy.value.owner == owner) {
                    val updated = _privacy.value.copy(
                        exportRequest = if (operation == PrivacyOperation.EXPORT) {
                            request
                        } else {
                            _privacy.value.exportRequest
                        },
                        deletionRequest = if (operation == PrivacyOperation.DELETE) {
                            request
                        } else {
                            _privacy.value.deletionRequest
                        },
                        exportRequestId = if (operation == PrivacyOperation.EXPORT) {
                            request.id
                        } else {
                            _privacy.value.exportRequestId
                        },
                        deletionRequestId = if (operation == PrivacyOperation.DELETE) {
                            request.id
                        } else {
                            _privacy.value.deletionRequestId
                        },
                        exportIdempotencyKey = if (operation == PrivacyOperation.EXPORT) {
                            null
                        } else {
                            _privacy.value.exportIdempotencyKey
                        },
                        deletionIdempotencyKey = if (operation == PrivacyOperation.DELETE) {
                            null
                        } else {
                            _privacy.value.deletionIdempotencyKey
                        },
                        error = null,
                    )
                    withContext(Dispatchers.IO) {
                        privacyStore.save(owner, updated.savedPrivacyRequests())
                    }
                    _privacy.value = updated.copy(busy = false)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_privacy.value.owner == owner) {
                    _privacy.value = _privacy.value.copy(busy = false, error = privacyError(e))
                }
            }
        }
    }

    internal fun confirmPrivacyDeletion(owner: UUID) {
        if (session.value?.me?.device?.id != owner) return
        val current = _privacy.value.takeIf { it.owner == owner } ?: return
        val request = current.deletionRequest ?: return
        val digest = request.actionDigest ?: return
        val userId = session.value?.me?.user?.id ?: return
        if (request.status != PrivacyRequestStatus.AWAITING_CONFIRMATION) return
        if (current.busy || current.deletionConfirmed != null) return

        _privacy.value = current.copy(busy = true, error = null)
        viewModelScope.launch {
            try {
                val confirmed = sessions.authorized(owner) {
                    api.confirmPrivacyDeletion(it, request.id, digest)
                }
                val receipt = confirmed.copy(actionDigest = null)
                val persistenceError = try {
                    withContext(Dispatchers.IO) {
                        store.savePrivacyDeletionReceipt(
                            PrivacyDeletionReceipt(userId = userId, response = receipt),
                        )
                    }
                    null
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    PrivacyError.DELETION_RECEIPT_SAVE
                }
                if (_privacy.value.owner == owner) {
                    _privacy.value = _privacy.value.copy(
                        deletionRequest = receipt,
                        deletionConfirmed = receipt,
                        busy = false,
                        error = persistenceError,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_privacy.value.owner == owner) {
                    _privacy.value = _privacy.value.copy(busy = false, error = privacyError(e))
                }
            }
        }
    }

    internal fun retrySavePrivacyDeletionReceipt(owner: UUID) {
        if (session.value?.me?.device?.id != owner) return
        val current = _privacy.value.takeIf { it.owner == owner } ?: return
        val response = current.deletionConfirmed ?: return
        val userId = session.value?.me?.user?.id ?: return
        if (current.busy || current.error != PrivacyError.DELETION_RECEIPT_SAVE) return

        _privacy.value = current.copy(busy = true, error = null)
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) {
                    store.savePrivacyDeletionReceipt(
                        PrivacyDeletionReceipt(userId = userId, response = response.copy(actionDigest = null)),
                    )
                }
                if (_privacy.value.owner == owner) {
                    _privacy.value = _privacy.value.copy(busy = false, error = null)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                if (_privacy.value.owner == owner) {
                    _privacy.value = _privacy.value.copy(busy = false, error = PrivacyError.DELETION_RECEIPT_SAVE)
                }
            }
        }
    }

    internal fun refreshPrivacyExport(owner: UUID) = refreshPrivacy(owner)

    internal fun downloadPrivacyExport(owner: UUID, requestId: UUID, destination: Uri) {
        if (session.value?.me?.device?.id != owner) return
        val current = _privacy.value.takeIf { it.owner == owner } ?: return
        if (current.busy || current.exportRequest?.id != requestId) return
        if (current.exportRequest.status != PrivacyRequestStatus.COMPLETED) return

        _privacy.value = current.copy(
            busy = true,
            exportDownloading = true,
            exportSaved = false,
            error = null,
        )
        viewModelScope.launch {
            try {
                val archive = sessions.authorized(owner) {
                    api.downloadPrivacyExport(it, requestId)
                }
                withContext(Dispatchers.IO) {
                    archive.use { body ->
                        val output = app.contentResolver.openOutputStream(destination)
                            ?: throw IOException("Could not open export destination")
                        output.use { body.byteStream().copyTo(it) }
                    }
                }
                if (_privacy.value.owner == owner) {
                    _privacy.value = _privacy.value.copy(
                        busy = false,
                        exportDownloading = false,
                        exportSaved = true,
                        error = null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_privacy.value.owner == owner) {
                    _privacy.value = _privacy.value.copy(
                        busy = false,
                        exportDownloading = false,
                        error = privacyError(e, exportDownload = true),
                    )
                }
            }
        }
    }

    private fun privacyError(error: Exception, exportDownload: Boolean = false) = when {
        error is SessionEndedException -> PrivacyError.SESSION_REQUIRED
        error is ApiException && error.code == "rate_limited" -> PrivacyError.RATE_LIMITED
        error is PrivacyRequestStoreException -> PrivacyError.LOCAL_STORAGE
        exportDownload -> PrivacyError.EXPORT_DOWNLOAD
        error is IOException -> PrivacyError.NETWORK
        else -> PrivacyError.SERVER
    }

    private fun privacyState(owner: UUID?): PrivacyUiState {
        val saved = owner?.let(privacyStore::load) ?: SavedPrivacyRequests()
        val receipt = store.load().privacyDeletionReceipt
        val currentUserId = sessions.session.value?.me?.user?.id
        return PrivacyUiState(
            owner = owner,
            deletionConfirmed = receipt?.takeIf {
                owner == null || it.userId == currentUserId
            }?.response,
            exportRequestId = saved.exportRequestId,
            deletionRequestId = saved.deletionRequestId,
            exportIdempotencyKey = saved.exportIdempotencyKey,
            deletionIdempotencyKey = saved.deletionIdempotencyKey,
        )
    }

    private fun PrivacyUiState.savedPrivacyRequests() = SavedPrivacyRequests(
        exportRequestId = exportRequest?.id ?: exportRequestId,
        deletionRequestId = deletionRequest?.id ?: deletionRequestId,
        exportIdempotencyKey = exportIdempotencyKey,
        deletionIdempotencyKey = deletionIdempotencyKey,
    )

    internal fun refreshGoogleIntegration(owner: UUID) {
        if (session.value?.me?.device?.id != owner) return
        if (_googleIntegration.value.owner == owner && _googleIntegration.value.loading) return
        googleIntegrationJob?.cancel()
        val current = _googleIntegration.value.takeIf { it.owner == owner }
            ?: GoogleIntegrationUiState(owner = owner)
        _googleIntegration.value = current.copy(loading = true, error = null, notice = null)
        googleIntegrationJob = viewModelScope.launch { loadGoogleIntegration(owner) }
    }

    internal suspend fun startGoogleConnection(owner: UUID): String? {
        if (session.value?.me?.device?.id != owner) return null
        _googleIntegration.value = _googleIntegration.value.copy(
            owner = owner,
            startingAuthorization = true,
            error = null,
        )
        return try {
            val response = sessions.authorized(owner) { api.googleConnect(it) }
            if (_googleIntegration.value.owner == owner) {
                _googleIntegration.value = _googleIntegration.value.copy(startingAuthorization = false)
            }
            response.authorizationUrl
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (_googleIntegration.value.owner == owner) {
                _googleIntegration.value = _googleIntegration.value.copy(
                    startingAuthorization = false,
                    error = googleIntegrationError(e),
                )
            }
            null
        }
    }

    internal fun setGoogleIntegrationError(owner: UUID, error: GoogleIntegrationError) {
        if (_googleIntegration.value.owner == owner) {
            _googleIntegration.value = _googleIntegration.value.copy(error = error)
        }
    }

    internal fun refreshGoogleCalendars(owner: UUID, connectionId: UUID) {
        if (session.value?.me?.device?.id != owner) return
        val current = _googleIntegration.value
        if (current.owner != owner || connectionId in current.busyConnectionIds) return
        _googleIntegration.value = current.copy(
            busyConnectionIds = current.busyConnectionIds + connectionId,
            error = null,
        )
        viewModelScope.launch {
            try {
                val calendars = sessions.authorized(owner) {
                    api.refreshGoogleCalendars(it, connectionId)
                }
                if (_googleIntegration.value.owner == owner) {
                    _googleIntegration.value = _googleIntegration.value.copy(
                        calendars = replaceGoogleCalendars(
                            _googleIntegration.value.calendars,
                            connectionId,
                            calendars,
                        ),
                        error = null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_googleIntegration.value.owner == owner) {
                    _googleIntegration.value = _googleIntegration.value.copy(
                        error = googleIntegrationError(e),
                    )
                }
            } finally {
                if (_googleIntegration.value.owner == owner) {
                    _googleIntegration.value = _googleIntegration.value.copy(
                        busyConnectionIds = _googleIntegration.value.busyConnectionIds - connectionId,
                    )
                }
            }
        }
    }

    internal fun updateGoogleCalendarPermissions(
        owner: UUID,
        entry: GoogleCalendarEntry,
        sharingEnabled: Boolean,
        actionsEnabled: Boolean,
    ) {
        if (session.value?.me?.device?.id != owner) return
        val current = _googleIntegration.value
        if (current.owner != owner || entry.calendar.id in current.busyCalendarIds) return
        _googleIntegration.value = current.copy(
            busyCalendarIds = current.busyCalendarIds + entry.calendar.id,
            error = null,
        )
        viewModelScope.launch {
            try {
                val updated = sessions.authorized(owner) {
                    api.updateGoogleCalendarPermissions(
                        it,
                        entry.calendar.id,
                        GoogleCalendarPermissions(sharingEnabled, actionsEnabled),
                    )
                }
                if (_googleIntegration.value.owner == owner) {
                    _googleIntegration.value = _googleIntegration.value.copy(
                        calendars = _googleIntegration.value.calendars.map {
                            if (it.calendar.id == updated.id) it.copy(calendar = updated) else it
                        },
                        error = null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_googleIntegration.value.owner == owner) {
                    _googleIntegration.value = _googleIntegration.value.copy(
                        error = googleIntegrationError(e),
                    )
                }
            } finally {
                if (_googleIntegration.value.owner == owner) {
                    _googleIntegration.value = _googleIntegration.value.copy(
                        busyCalendarIds = _googleIntegration.value.busyCalendarIds - entry.calendar.id,
                    )
                }
            }
        }
    }

    internal fun disconnectGoogleConnection(owner: UUID, connectionId: UUID) {
        if (session.value?.me?.device?.id != owner) return
        val current = _googleIntegration.value
        if (current.owner != owner || connectionId in current.busyConnectionIds) return
        _googleIntegration.value = current.copy(
            busyConnectionIds = current.busyConnectionIds + connectionId,
            error = null,
        )
        viewModelScope.launch {
            var disconnected = false
            try {
                sessions.authorized(owner) { api.disconnectGoogleConnection(it, connectionId) }
                disconnected = true
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_googleIntegration.value.owner == owner) {
                    _googleIntegration.value = _googleIntegration.value.copy(
                        error = googleIntegrationError(e),
                    )
                }
            } finally {
                if (_googleIntegration.value.owner == owner) {
                    _googleIntegration.value = _googleIntegration.value.copy(
                        busyConnectionIds = _googleIntegration.value.busyConnectionIds - connectionId,
                    )
                }
            }
            if (disconnected) refreshGoogleIntegration(owner)
        }
    }

    internal fun loadGoogleCalendarEvents(
        owner: UUID,
        calendarId: UUID,
        timeMin: OffsetDateTime,
        timeMax: OffsetDateTime,
        query: String?,
    ) {
        if (session.value?.me?.device?.id != owner) return
        calendarEventsJob?.cancel()
        _googleCalendarActions.value = _googleCalendarActions.value.copy(
            owner = owner,
            calendarId = calendarId,
            timeMin = timeMin,
            timeMax = timeMax,
            query = query,
            loadingEvents = true,
            error = null,
        )
        calendarEventsJob = viewModelScope.launch {
            try {
                val events = sessions.authorized(owner) {
                    api.googleCalendarEvents(it, calendarId, timeMin, timeMax, query)
                }
                if (_googleCalendarActions.value.owner == owner &&
                    _googleCalendarActions.value.calendarId == calendarId
                ) {
                    _googleCalendarActions.value = _googleCalendarActions.value.copy(
                        events = events,
                        loadingEvents = false,
                        error = null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_googleCalendarActions.value.owner == owner) {
                    _googleCalendarActions.value = _googleCalendarActions.value.copy(
                        loadingEvents = false,
                        error = googleIntegrationError(e),
                    )
                }
            }
        }
    }

    internal fun stageGoogleCalendarAction(
        owner: UUID,
        idempotencyKey: UUID,
        body: GoogleCalendarActionCreate,
    ) {
        if (session.value?.me?.device?.id != owner) return
        _googleCalendarActions.value = _googleCalendarActions.value.copy(
            owner = owner,
            savingAction = true,
            action = null,
            error = null,
        )
        viewModelScope.launch {
            try {
                val action = sessions.authorized(owner) {
                    api.createGoogleCalendarAction(it, idempotencyKey, body)
                }
                if (_googleCalendarActions.value.owner == owner) {
                    _googleCalendarActions.value = _googleCalendarActions.value.copy(
                        action = action,
                        savingAction = false,
                        error = null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_googleCalendarActions.value.owner == owner) {
                    _googleCalendarActions.value = _googleCalendarActions.value.copy(
                        savingAction = false,
                        error = googleIntegrationError(e),
                    )
                }
            }
        }
    }

    internal fun resolveGoogleCalendarAction(owner: UUID) {
        if (session.value?.me?.device?.id != owner) return
        val action = _googleCalendarActions.value
            .takeIf { it.owner == owner }
            ?.action
            ?.takeIf {
                it.status in setOf(
                    GoogleCalendarActionStatus.PENDING,
                    GoogleCalendarActionStatus.OUTCOME_UNKNOWN,
                )
            }
            ?: return
        _googleCalendarActions.value = _googleCalendarActions.value.copy(
            savingAction = true,
            error = null,
        )
        viewModelScope.launch {
            try {
                val resolved = sessions.authorized(owner) {
                    api.resolveGoogleCalendarAction(it, action.id, action.actionDigest)
                }
                if (_googleCalendarActions.value.owner == owner) {
                    _googleCalendarActions.value = _googleCalendarActions.value.copy(
                        action = resolved,
                        savingAction = false,
                        error = null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_googleCalendarActions.value.owner == owner) {
                    _googleCalendarActions.value = _googleCalendarActions.value.copy(
                        savingAction = false,
                        error = googleIntegrationError(e),
                    )
                }
            }
        }
    }

    internal fun dismissGoogleCalendarAction(owner: UUID) {
        if (_googleCalendarActions.value.owner == owner) {
            _googleCalendarActions.value = _googleCalendarActions.value.copy(action = null, error = null)
        }
    }

    private suspend fun loadGoogleIntegration(
        owner: UUID,
        notice: GoogleIntegrationNotice? = null,
        redeemedConnection: GoogleConnectionDetail? = null,
    ) {
        try {
            var status = sessions.authorized(owner) { api.googleIntegrationStatus(it) }
            val priorCalendars = _googleIntegration.value
                .takeIf { it.owner == owner }
                ?.calendars
                .orEmpty()
            val connectedIds = status.connections
                .filter { it.status == GoogleConnectionStatus.CONNECTED }
                .mapTo(mutableSetOf()) { it.id }
            val calendars = priorCalendars.filter { it.connectionId in connectedIds }.toMutableList()
            var refreshError: GoogleIntegrationError? = null
            status.connections.filter { it.status == GoogleConnectionStatus.CONNECTED }.forEach { connection ->
                if (status.connections.none {
                        it.id == connection.id && it.status == GoogleConnectionStatus.CONNECTED
                    }
                ) return@forEach
                if (connection.id == redeemedConnection?.id) {
                    calendars.removeAll { it.connectionId == connection.id }
                    calendars += redeemedConnection.calendars.map {
                        GoogleCalendarEntry(connection.id, it)
                    }
                    return@forEach
                }
                try {
                    val found = sessions.authorized(owner) {
                        api.refreshGoogleCalendars(it, connection.id)
                    }
                    calendars.removeAll { it.connectionId == connection.id }
                    calendars += found.map { GoogleCalendarEntry(connection.id, it) }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    refreshError = refreshError ?: googleIntegrationError(e)
                    val refreshedStatus = try {
                        sessions.authorized(owner) { api.googleIntegrationStatus(it) }
                    } catch (statusError: CancellationException) {
                        throw statusError
                    } catch (statusError: Exception) {
                        refreshError = refreshError ?: googleIntegrationError(statusError)
                        null
                    }
                    val reconciled = reconcileGoogleCalendarRefreshFailure(
                        status = status,
                        connectionId = connection.id,
                        calendars = calendars,
                        refreshedStatus = refreshedStatus,
                    )
                    status = reconciled.status
                    calendars.clear()
                    calendars.addAll(reconciled.calendars)
                }
            }
            if (_googleIntegration.value.owner == owner && session.value?.me?.device?.id == owner) {
                _googleIntegration.value = _googleIntegration.value.copy(
                    status = status,
                    calendars = calendars,
                    loading = false,
                    error = refreshError,
                    notice = notice,
                )
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (_googleIntegration.value.owner == owner) {
                _googleIntegration.value = _googleIntegration.value.copy(
                    loading = false,
                    error = googleIntegrationError(e),
                    notice = notice,
                )
            }
        }
    }

    private fun googleIntegrationError(error: Exception): GoogleIntegrationError = when (error) {
        is SessionEndedException -> GoogleIntegrationError.SESSION_REQUIRED
        is IOException -> GoogleIntegrationError.NETWORK
        is ApiException -> when (error.code) {
            "bad_request" -> GoogleIntegrationError.AUTHORIZATION_FAILED
            "rate_limited" -> GoogleIntegrationError.RATE_LIMITED
            "unavailable" -> GoogleIntegrationError.SERVER
            else -> GoogleIntegrationError.SERVER
        }
        else -> GoogleIntegrationError.SERVER
    }

    private fun googleCallbackError(error: Exception): GoogleIntegrationError =
        if (error is ApiException && error.code == "not_found") {
            GoogleIntegrationError.CALLBACK_INVALID
        } else {
            googleIntegrationError(error)
        }

    private fun replaceGoogleCalendars(
        current: List<GoogleCalendarEntry>,
        connectionId: UUID,
        calendars: List<GoogleCalendar>,
    ): List<GoogleCalendarEntry> =
        current.filterNot { it.connectionId == connectionId } +
            calendars.map { GoogleCalendarEntry(connectionId, it) }

    internal fun refreshNotifications(
        owner: UUID,
        notificationId: UUID? = notificationOpenEvent.value?.notificationId,
    ) {
        if (session.value?.me?.device?.id != owner) return
        notificationJob?.cancel()
        _notifications.value = _notifications.value.copy(
            owner = owner,
            targetNotificationId = notificationId,
            historyLoaded = false,
            loading = true,
            error = null,
        )
        notificationJob = viewModelScope.launch {
            try {
                val data = sessions.authorized(owner) { token ->
                    Triple(
                        api.reminders(token).items,
                        api.notificationHistory(token, notificationId = notificationId).items,
                        api.notificationPreferences(token),
                    )
                }
                if (_notifications.value.owner == owner) {
                    _notifications.value = NotificationUiState(
                        owner = owner,
                        reminders = data.first,
                        history = data.second,
                        preferences = data.third,
                        targetNotificationId = notificationId,
                        historyLoaded = true,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_notifications.value.owner == owner) {
                    _notifications.value = _notifications.value.copy(
                        loading = false,
                        historyLoaded = false,
                        error = e.message ?: e.javaClass.simpleName,
                    )
                }
            }
        }
    }

    internal suspend fun actOnReminder(owner: UUID, reminderId: UUID, action: ReminderAction) {
        if (session.value?.me?.device?.id != owner) return
        sessions.authorized(owner) {
            api.actOnReminder(it, reminderId, UUID.randomUUID(), action)
        }
        if (session.value?.me?.device?.id == owner) refreshNotifications(owner)
    }

    internal suspend fun updateNotificationPreferences(
        owner: UUID,
        preferences: NotificationPreferences,
    ) {
        if (session.value?.me?.device?.id != owner) return
        sessions.authorized(owner) { api.updateNotificationPreferences(it, preferences) }
        if (session.value?.me?.device?.id == owner) refreshNotifications(owner)
    }

    internal suspend fun registerPushDevice(owner: UUID, token: String?, permission: String) {
        sessions.authorized(owner) {
            api.registerPushDevice(it, PushDeviceRegistration(token = token, permission = permission))
        }
    }

    internal fun refreshRecipes(owner: UUID) {
        if (session.value?.me?.device?.id != owner) return
        recipeJob?.cancel()
        _recipes.value = _recipes.value.copy(owner = owner, loading = true, error = null)
        recipeJob = viewModelScope.launch {
            try {
                val page = sessions.authorized(owner) { api.recipeDrafts(it) }
                if (_recipes.value.owner == owner) {
                    _recipes.value = _recipes.value.copy(
                        drafts = page.items,
                        loading = false,
                        error = null,
                    )
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (_recipes.value.owner == owner) {
                    _recipes.value = _recipes.value.copy(
                        loading = false,
                        error = e.message ?: e.javaClass.simpleName,
                    )
                }
            }
        }
    }

    internal suspend fun searchRecipes(owner: UUID, query: String) {
        if (query.isBlank() || session.value?.me?.device?.id != owner) return
        try {
            val page = sessions.authorized(owner) { api.searchRecipes(it, query) }
            if (_recipes.value.owner == owner) {
                _recipes.value = _recipes.value.copy(query = query, results = page.items, error = null)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (_recipes.value.owner == owner) {
                _recipes.value = _recipes.value.copy(
                    query = query,
                    error = e.message ?: e.javaClass.simpleName,
                )
            }
            throw e
        }
    }

    internal suspend fun updateRecipeDraft(owner: UUID, draftId: UUID, payload: RecipePayload) {
        if (session.value?.me?.device?.id != owner) return
        sessions.authorized(owner) { api.updateRecipeDraft(it, draftId, payload) }
        if (session.value?.me?.device?.id == owner) refreshRecipes(owner)
    }

    internal suspend fun confirmRecipeDraft(owner: UUID, draftId: UUID) {
        if (session.value?.me?.device?.id != owner) return
        sessions.authorized(owner) { api.confirmRecipeDraft(it, draftId) }
        if (session.value?.me?.device?.id == owner) {
            refreshRecipes(owner)
            refreshInbox(owner)
        }
    }

    internal suspend fun retryRecipeDraft(owner: UUID, draftId: UUID) {
        if (session.value?.me?.device?.id != owner) return
        sessions.authorized(owner) { api.retryRecipeDraft(it, draftId) }
        if (session.value?.me?.device?.id == owner) refreshRecipes(owner)
    }

    internal suspend fun refreshRecipeDraft(owner: UUID, draftId: UUID) {
        if (session.value?.me?.device?.id != owner) return
        val current = _recipes.value
        if (current.owner != owner || draftId in current.refreshingDrafts) return
        _recipes.value = current.copy(
            refreshingDrafts = current.refreshingDrafts + draftId,
            refreshFailedDrafts = current.refreshFailedDrafts - draftId,
        )
        try {
            val result = sessions.authorized(owner) { api.refreshRecipeDraft(it, draftId) }
            if (session.value?.me?.device?.id == owner && _recipes.value.owner == owner) {
                val refreshed = _recipes.value
                _recipes.value = refreshed.copy(
                    drafts = refreshed.drafts.map { if (it.id == draftId) result.draft else it },
                    currentKitchenRecipes = refreshed.currentKitchenRecipes + (
                        draftId to result.currentRecipe
                    ),
                    refreshFailedDrafts = refreshed.refreshFailedDrafts - draftId,
                    error = null,
                )
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (session.value?.me?.device?.id == owner && _recipes.value.owner == owner) {
                _recipes.value = _recipes.value.copy(
                    refreshFailedDrafts = _recipes.value.refreshFailedDrafts + draftId,
                )
            }
            throw e
        } finally {
            if (session.value?.me?.device?.id == owner && _recipes.value.owner == owner) {
                _recipes.value = _recipes.value.copy(
                    refreshingDrafts = _recipes.value.refreshingDrafts - draftId,
                )
            }
        }
    }

    internal suspend fun searchMovies(owner: UUID, query: String, language: String) {
        if (query.isBlank() || session.value?.me?.device?.id != owner) return
        _movies.value = _movies.value.copy(
            query = query,
            loading = true,
            selected = null,
            confirmation = null,
            stageKey = null,
            error = null,
        )
        try {
            val results = sessions.authorized(owner) { api.searchMovies(it, query, language) }
            if (_movies.value.owner == owner) {
                _movies.value = _movies.value.copy(results = results, loading = false)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (_movies.value.owner == owner) {
                _movies.value = _movies.value.copy(loading = false, error = e.message ?: e.javaClass.simpleName)
            }
            throw e
        }
    }

    internal fun selectMovie(owner: UUID, candidate: TMDBCandidate) {
        if (_movies.value.owner != owner || session.value?.me?.device?.id != owner) return
        _movies.value = _movies.value.copy(
            selected = candidate,
            confirmation = null,
            stageKey = null,
            error = null,
        )
    }

    internal fun selectMovieCategory(owner: UUID, category: MovieCategory) {
        if (_movies.value.owner != owner || session.value?.me?.device?.id != owner) return
        _movies.value = _movies.value.copy(
            category = category,
            confirmation = null,
            stageKey = null,
            error = null,
        )
    }

    internal suspend fun stageMovie(owner: UUID) {
        val current = _movies.value
        val candidate = current.selected ?: return
        if (current.owner != owner || session.value?.me?.device?.id != owner) return
        val key = current.stageKey ?: UUID.randomUUID()
        _movies.value = current.copy(stageKey = key, saving = true, error = null)
        try {
            val confirmation = sessions.authorized(owner) {
                api.createMovieConfirmation(
                    it,
                    key,
                    MovieSafeAddRequest(candidate.tmdbId, candidate.tmdbType, current.category),
                )
            }
            if (_movies.value.owner == owner) {
                _movies.value = _movies.value.copy(confirmation = confirmation, saving = false)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (_movies.value.owner == owner) {
                _movies.value = _movies.value.copy(saving = false, error = e.message ?: e.javaClass.simpleName)
            }
            throw e
        }
    }

    internal suspend fun confirmMovie(owner: UUID) {
        val current = _movies.value
        val confirmation = current.confirmation ?: return
        if (current.owner != owner || session.value?.me?.device?.id != owner) return
        _movies.value = current.copy(saving = true, error = null)
        try {
            val resolved = sessions.authorized(owner) {
                api.resolveMovieConfirmation(it, confirmation.id, confirmation.actionDigest)
            }
            if (_movies.value.owner == owner) {
                _movies.value = _movies.value.copy(confirmation = resolved, saving = false)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (_movies.value.owner == owner) {
                _movies.value = _movies.value.copy(saving = false, error = e.message ?: e.javaClass.simpleName)
            }
            throw e
        }
    }

    internal suspend fun cancelMovie(owner: UUID) {
        val current = _movies.value
        val confirmation = current.confirmation ?: return
        if (current.owner != owner || session.value?.me?.device?.id != owner) return
        _movies.value = current.copy(saving = true, error = null)
        try {
            val cancelled = sessions.authorized(owner) {
                api.cancelMovieConfirmation(it, confirmation.id)
            }
            if (_movies.value.owner == owner) {
                _movies.value = _movies.value.copy(confirmation = cancelled, saving = false)
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (_movies.value.owner == owner) {
                _movies.value = _movies.value.copy(saving = false, error = e.message ?: e.javaClass.simpleName)
            }
            throw e
        }
    }

    internal fun refreshConversation(owner: UUID, automatic: Boolean = false) {
        val current = _conversation.value
        if (current.owner != owner) return
        if (automatic && conversationJob?.isActive == true) return
        val snapshot = current.snapshot
        if (snapshot == null) {
            restoreConversation(owner)
            return
        }
        conversationJob?.cancel()
        conversationJob = viewModelScope.launch {
            try {
                if (!automatic) _conversation.value = current.copy(loading = true, unavailable = false)
                _conversation.value = ConversationUiState(
                    owner = owner,
                    snapshot = conversations.catchUp(owner, snapshot),
                )
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                if (!automatic) _conversation.value = current.copy(loading = false, unavailable = true)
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
        if (request is ResolveRequest.Confirm && session.value?.me?.device?.id == owner) {
            refreshRecipes(owner)
        }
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

    internal fun acknowledgePrivacyDeletion() {
        if (_privacy.value.deletionConfirmed == null) return
        viewModelScope.launch {
            try {
                withContext(Dispatchers.IO) { store.savePrivacyDeletionReceipt(null) }
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                _privacy.value = _privacy.value.copy(error = PrivacyError.LOCAL_STORAGE)
                return@launch
            }
            if (session.value == null) {
                _privacy.value = PrivacyUiState()
            } else {
                sessions.logout()
            }
        }
    }

    private fun deviceInfo() = DeviceInfo(
        name = "${Build.MANUFACTURER} ${Build.MODEL}".trim().take(80).ifEmpty { "Android" },
        platform = "android",
        osVersion = "Android ${Build.VERSION.RELEASE}".take(32),
        appVersion = BuildConfig.VERSION_NAME.take(32),
    )
}
