package ru.miveralta.assistant.testing

import java.time.Instant
import java.util.UUID
import kotlinx.coroutines.yield
import ru.miveralta.assistant.api.AuthApi
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.api.model.DeviceSummary
import ru.miveralta.assistant.api.model.CaptureStatus
import ru.miveralta.assistant.api.model.Conversation
import ru.miveralta.assistant.api.model.EnrollmentChallenge
import ru.miveralta.assistant.api.model.EnrollmentCreateRequest
import ru.miveralta.assistant.api.model.EnrollmentStatusResponse
import ru.miveralta.assistant.api.model.FamilySummary
import ru.miveralta.assistant.api.model.FamilyMember
import ru.miveralta.assistant.api.model.Idea
import ru.miveralta.assistant.api.model.IdeaCreate
import ru.miveralta.assistant.api.model.IdeaPatch
import ru.miveralta.assistant.api.model.Me
import ru.miveralta.assistant.api.model.Interaction
import ru.miveralta.assistant.api.model.Message
import ru.miveralta.assistant.api.model.Page
import ru.miveralta.assistant.api.model.PreparationItem
import ru.miveralta.assistant.api.model.PreparationItemPatch
import ru.miveralta.assistant.api.model.RelationshipDecision
import ru.miveralta.assistant.api.model.RelationshipSuggestion
import ru.miveralta.assistant.api.model.ResolveRequest
import ru.miveralta.assistant.api.model.SearchHit
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.ShoppingItem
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
import ru.miveralta.assistant.api.model.UserSummary

val T0: Instant = Instant.parse("2025-01-01T10:00:00Z")

fun session(
    access: String = "access-1",
    refresh: String = "refresh-1",
    accessExpiresAt: Instant = T0.plusSeconds(900),
) = DeviceSession(
    tokenType = "Bearer",
    accessToken = access,
    accessExpiresAt = accessExpiresAt,
    refreshToken = refresh,
    refreshExpiresAt = T0.plusSeconds(90L * 86400),
    me = Me(
        user = UserSummary(UUID(0, 1), "Anna"),
        family = FamilySummary(UUID(0, 2), "Miveralta", "Europe/Madrid"),
        device = DeviceSummary(UUID(0, 3), "Pixel"),
    ),
)

fun challenge(code: String = "1234-5678-9012", interval: Int = 3) = EnrollmentChallenge(
    requestId = UUID(0, 10),
    code = code,
    pollingToken = "poll-1",
    expiresAt = T0.plusSeconds(600),
    pollIntervalSeconds = interval,
)

/** Scripted [AuthApi]: each call takes the next answer from its queue (a value or a thrown error). */
class FakeAuthApi : AuthApi {
    val createAnswers = ArrayDeque<() -> EnrollmentChallenge>()
    val statusAnswers = ArrayDeque<() -> EnrollmentStatusResponse>()
    val refreshAnswers = ArrayDeque<() -> DeviceSession>()

    val createKeys = mutableListOf<UUID>()
    val createBodies = mutableListOf<EnrollmentCreateRequest>()
    var statusCalls = 0
    val cancelled = mutableListOf<UUID>()
    val refreshedWith = mutableListOf<String>()
    val loggedOut = mutableListOf<String>()
    var currentConversationAnswer: suspend () -> Conversation =
        { throw UnsupportedOperationException("currentConversation is not configured in FakeAuthApi") }
    var messagesAnswer: suspend (UUID, String?, Long?, Int) -> Page<Message> =
        { _, _, _, _ -> throw UnsupportedOperationException("messages is not configured in FakeAuthApi") }
    var getCaptureAnswer: suspend (UUID) -> Capture =
        { throw UnsupportedOperationException("getCapture is not configured in FakeAuthApi") }
    val messageAfterSeqs = mutableListOf<Long?>()
    val captureRequests = mutableListOf<UUID>()

    override suspend fun createEnrollment(idempotencyKey: UUID, body: EnrollmentCreateRequest): EnrollmentChallenge {
        createKeys += idempotencyKey
        createBodies += body
        return createAnswers.removeFirst()()
    }

    override suspend fun enrollmentStatus(requestId: UUID, pollingToken: String): EnrollmentStatusResponse {
        statusCalls++
        return statusAnswers.removeFirst()()
    }

    override suspend fun cancelEnrollment(requestId: UUID, pollingToken: String) {
        cancelled += requestId
    }

    override suspend fun refresh(refreshToken: String): DeviceSession {
        refreshedWith += refreshToken
        yield() // Lets concurrent callers reach the refresh while this one is in flight.
        return refreshAnswers.removeFirst()()
    }

    override suspend fun logout(accessToken: String) {
        loggedOut += accessToken
    }

    override suspend fun me(accessToken: String): Me = session().me

    override suspend fun getCapture(accessToken: String, captureId: UUID): Capture {
        captureRequests += captureId
        return getCaptureAnswer(captureId)
    }

    override suspend fun currentConversation(accessToken: String): Conversation =
        currentConversationAnswer()

    override suspend fun messages(
        accessToken: String,
        conversationId: UUID,
        cursor: String?,
        afterSeq: Long?,
        limit: Int,
    ): Page<Message> {
        messageAfterSeqs += afterSeq
        return messagesAnswer(conversationId, cursor, afterSeq, limit)
    }

    override suspend fun interactions(
        accessToken: String,
        status: String?,
        cursor: String?,
        limit: Int,
    ): Page<Interaction> =
        throw UnsupportedOperationException("interactions is not configured in FakeAuthApi")

    override suspend fun resolveInteraction(
        accessToken: String,
        interactionId: UUID,
        idempotencyKey: UUID,
        body: ResolveRequest,
    ): Interaction =
        throw UnsupportedOperationException("resolveInteraction is not configured in FakeAuthApi")

    override suspend fun search(
        accessToken: String,
        q: String,
        createdAfter: Instant?,
        createdBefore: Instant?,
        status: CaptureStatus?,
        limit: Int,
        cursor: String?,
    ): Page<SearchHit> = throw UnsupportedOperationException("search is not configured in FakeAuthApi")

    override suspend fun relationshipSuggestions(
        accessToken: String,
        status: String,
        limit: Int,
        cursor: String?,
    ): Page<RelationshipSuggestion> =
        throw UnsupportedOperationException("relationshipSuggestions is not configured in FakeAuthApi")

    override suspend fun resolveRelationship(
        accessToken: String,
        relationshipId: UUID,
        decision: RelationshipDecision,
    ): RelationshipSuggestion =
        throw UnsupportedOperationException("resolveRelationship is not configured in FakeAuthApi")

    override suspend fun undoRelationship(
        accessToken: String,
        relationshipId: UUID,
    ): RelationshipSuggestion =
        throw UnsupportedOperationException("undoRelationship is not configured in FakeAuthApi")

    override suspend fun familyMembers(accessToken: String): List<FamilyMember> =
        throw UnsupportedOperationException("familyMembers is not configured in FakeAuthApi")

    override suspend fun ideas(
        accessToken: String,
        cursor: String?,
        limit: Int,
        query: String?,
    ): Page<Idea> =
        throw UnsupportedOperationException("ideas is not configured in FakeAuthApi")

    override suspend fun getIdea(accessToken: String, ideaId: UUID): Idea =
        throw UnsupportedOperationException("getIdea is not configured in FakeAuthApi")

    override suspend fun createIdea(
        accessToken: String,
        key: UUID,
        body: IdeaCreate,
    ): Idea = throw UnsupportedOperationException("createIdea is not configured in FakeAuthApi")

    override suspend fun updateIdea(
        accessToken: String,
        ideaId: UUID,
        body: IdeaPatch,
    ): Idea = throw UnsupportedOperationException("updateIdea is not configured in FakeAuthApi")

    override suspend fun archiveIdea(accessToken: String, ideaId: UUID) =
        throw UnsupportedOperationException("archiveIdea is not configured in FakeAuthApi")

    override suspend fun trips(
        accessToken: String,
        cursor: String?,
        limit: Int,
        query: String?,
    ): Page<Trip> =
        throw UnsupportedOperationException("trips is not configured in FakeAuthApi")

    override suspend fun getTrip(accessToken: String, tripId: UUID): Trip =
        throw UnsupportedOperationException("getTrip is not configured in FakeAuthApi")

    override suspend fun createTrip(
        accessToken: String,
        key: UUID,
        body: TripCreate,
    ): Trip = throw UnsupportedOperationException("createTrip is not configured in FakeAuthApi")

    override suspend fun updateTrip(
        accessToken: String,
        tripId: UUID,
        body: TripPatch,
    ): Trip = throw UnsupportedOperationException("updateTrip is not configured in FakeAuthApi")

    override suspend fun updateTripPreparationItem(
        accessToken: String,
        tripId: UUID,
        itemId: UUID,
        body: PreparationItemPatch,
    ): PreparationItem =
        throw UnsupportedOperationException("updateTripPreparationItem is not configured in FakeAuthApi")

    override suspend fun tripDateHistory(
        accessToken: String,
        tripId: UUID,
    ): List<TripDateChange> =
        throw UnsupportedOperationException("tripDateHistory is not configured in FakeAuthApi")

    override suspend fun archiveTrip(accessToken: String, tripId: UUID) =
        throw UnsupportedOperationException("archiveTrip is not configured in FakeAuthApi")

    override suspend fun tasks(accessToken: String, cursor: String?, limit: Int): Page<Task> =
        throw UnsupportedOperationException("tasks is not configured in FakeAuthApi")

    override suspend fun getTask(accessToken: String, taskId: UUID): Task =
        throw UnsupportedOperationException("getTask is not configured in FakeAuthApi")

    override suspend fun createTask(
        accessToken: String,
        key: UUID,
        body: TaskCreate,
    ): Task = throw UnsupportedOperationException("createTask is not configured in FakeAuthApi")

    override suspend fun updateTask(
        accessToken: String,
        taskId: UUID,
        body: TaskPatch,
    ): Task = throw UnsupportedOperationException("updateTask is not configured in FakeAuthApi")

    override suspend fun cancelTask(accessToken: String, taskId: UUID) =
        throw UnsupportedOperationException("cancelTask is not configured in FakeAuthApi")

    override suspend fun shoppingList(
        accessToken: String,
        cursor: String?,
        limit: Int,
    ): ShoppingList =
        throw UnsupportedOperationException("shoppingList is not configured in FakeAuthApi")

    override suspend fun addShoppingItem(
        accessToken: String,
        key: UUID,
        body: ShoppingItemCreate,
    ): ShoppingItem =
        throw UnsupportedOperationException("addShoppingItem is not configured in FakeAuthApi")

    override suspend fun updateShoppingItem(
        accessToken: String,
        itemId: UUID,
        body: ShoppingItemPatch,
    ): ShoppingItem =
        throw UnsupportedOperationException("updateShoppingItem is not configured in FakeAuthApi")

    override suspend fun purchaseShoppingItem(accessToken: String, itemId: UUID): ShoppingItem =
        throw UnsupportedOperationException("purchaseShoppingItem is not configured in FakeAuthApi")

    override suspend fun undoShoppingPurchase(accessToken: String, itemId: UUID): ShoppingItem =
        throw UnsupportedOperationException("undoShoppingPurchase is not configured in FakeAuthApi")

    override suspend fun removeShoppingItem(accessToken: String, itemId: UUID) =
        throw UnsupportedOperationException("removeShoppingItem is not configured in FakeAuthApi")
}
