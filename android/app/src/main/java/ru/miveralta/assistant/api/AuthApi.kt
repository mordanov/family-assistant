package ru.miveralta.assistant.api

import java.io.IOException
import java.time.Instant
import java.time.OffsetDateTime
import java.util.UUID
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.MultipartBody
import okhttp3.RequestBody
import okhttp3.ResponseBody
import retrofit2.HttpException
import retrofit2.Response
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.Multipart
import retrofit2.http.PATCH
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Part
import retrofit2.http.PUT
import retrofit2.http.Query
import retrofit2.http.Streaming
import ru.miveralta.assistant.api.model.ApiJson
import ru.miveralta.assistant.api.model.Attachment
import ru.miveralta.assistant.api.model.Conversation
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.CaptureCreate
import ru.miveralta.assistant.api.model.CaptureStatus
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.api.model.EnrollmentChallenge
import ru.miveralta.assistant.api.model.EnrollmentCreateRequest
import ru.miveralta.assistant.api.model.EnrollmentStatusResponse
import ru.miveralta.assistant.api.model.ErrorEnvelope
import ru.miveralta.assistant.api.model.FamilyMember
import ru.miveralta.assistant.api.model.GoogleCalendar
import ru.miveralta.assistant.api.model.GoogleCalendarAction
import ru.miveralta.assistant.api.model.GoogleCalendarActionCreate
import ru.miveralta.assistant.api.model.GoogleCalendarActionResolve
import ru.miveralta.assistant.api.model.GoogleCalendarEvent
import ru.miveralta.assistant.api.model.GoogleCalendarPermissions
import ru.miveralta.assistant.api.model.GoogleConnectResponse
import ru.miveralta.assistant.api.model.GoogleConnectionDetail
import ru.miveralta.assistant.api.model.GoogleIntegrationStatus
import ru.miveralta.assistant.api.model.GoogleCallbackRedemption
import ru.miveralta.assistant.api.model.Idea
import ru.miveralta.assistant.api.model.IdeaCreate
import ru.miveralta.assistant.api.model.IdeaPatch
import ru.miveralta.assistant.api.model.Interaction
import ru.miveralta.assistant.api.model.Message
import ru.miveralta.assistant.api.model.Me
import ru.miveralta.assistant.api.model.NotificationHistoryItem
import ru.miveralta.assistant.api.model.NotificationPreferences
import ru.miveralta.assistant.api.model.Page
import ru.miveralta.assistant.api.model.PrivacyRequestConfirm
import ru.miveralta.assistant.api.model.PrivacyRequestCreate
import ru.miveralta.assistant.api.model.PrivacyRequestView
import ru.miveralta.assistant.api.model.PrivacyUsage
import ru.miveralta.assistant.api.model.PreparationItem
import ru.miveralta.assistant.api.model.PreparationItemPatch
import ru.miveralta.assistant.api.model.RelationshipDecision
import ru.miveralta.assistant.api.model.RelationshipResolveRequest
import ru.miveralta.assistant.api.model.RelationshipSuggestion
import ru.miveralta.assistant.api.model.ResolveRequest
import ru.miveralta.assistant.api.model.SearchHit
import ru.miveralta.assistant.api.model.RefreshRequest
import ru.miveralta.assistant.api.model.PushDeviceRegistration
import ru.miveralta.assistant.api.model.PushDeviceRegistrationView
import ru.miveralta.assistant.api.model.Reminder
import ru.miveralta.assistant.api.model.ReminderAction
import ru.miveralta.assistant.api.model.RecipeDraft
import ru.miveralta.assistant.api.model.RecipePayload
import ru.miveralta.assistant.api.model.MovieConfirmation
import ru.miveralta.assistant.api.model.MovieConfirmationResolve
import ru.miveralta.assistant.api.model.MovieSafeAddRequest
import ru.miveralta.assistant.api.model.MovieSearchResult
import ru.miveralta.assistant.api.model.KitchenRecipeRef
import ru.miveralta.assistant.api.model.RecipeRefreshResult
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

/** A non-2xx answer from the backend, carrying the stable error [code]. */
class ApiException(val status: Int, val code: String?, val retryAfterSeconds: Long? = null) :
    Exception("HTTP $status ${code ?: ""}")

/**
 * Enrollment and session calls. Implementations throw [ApiException] for error responses and
 * [IOException] when the server cannot be reached.
 */
interface AuthApi {
    suspend fun createEnrollment(idempotencyKey: UUID, body: EnrollmentCreateRequest): EnrollmentChallenge
    suspend fun enrollmentStatus(requestId: UUID, pollingToken: String): EnrollmentStatusResponse
    suspend fun cancelEnrollment(requestId: UUID, pollingToken: String)
    suspend fun refresh(refreshToken: String): DeviceSession
    suspend fun logout(accessToken: String)
    suspend fun me(accessToken: String): Me
    suspend fun getCapture(accessToken: String, captureId: UUID): Capture
    suspend fun currentConversation(accessToken: String): Conversation
    suspend fun messages(
        accessToken: String,
        conversationId: UUID,
        cursor: String? = null,
        afterSeq: Long? = null,
        limit: Int = 50,
    ): Page<Message>
    suspend fun interactions(
        accessToken: String,
        status: String? = null,
        cursor: String? = null,
        limit: Int = 50,
    ): Page<Interaction>
    suspend fun resolveInteraction(
        accessToken: String,
        interactionId: UUID,
        idempotencyKey: UUID,
        body: ResolveRequest,
    ): Interaction
    suspend fun search(
        accessToken: String,
        q: String,
        createdAfter: Instant? = null,
        createdBefore: Instant? = null,
        status: CaptureStatus? = null,
        limit: Int = 20,
        cursor: String? = null,
    ): Page<SearchHit>
    suspend fun relationshipSuggestions(
        accessToken: String,
        status: String = "pending",
        limit: Int = 50,
        cursor: String? = null,
    ): Page<RelationshipSuggestion>
    suspend fun resolveRelationship(
        accessToken: String,
        relationshipId: UUID,
        decision: RelationshipDecision,
    ): RelationshipSuggestion
    suspend fun undoRelationship(accessToken: String, relationshipId: UUID): RelationshipSuggestion
    suspend fun familyMembers(accessToken: String): List<FamilyMember>
    suspend fun ideas(
        accessToken: String,
        cursor: String? = null,
        limit: Int = 50,
        query: String? = null,
    ): Page<Idea>
    suspend fun getIdea(accessToken: String, ideaId: UUID): Idea
    suspend fun createIdea(accessToken: String, key: UUID, body: IdeaCreate): Idea
    suspend fun updateIdea(accessToken: String, ideaId: UUID, body: IdeaPatch): Idea
    suspend fun archiveIdea(accessToken: String, ideaId: UUID)
    suspend fun trips(
        accessToken: String,
        cursor: String? = null,
        limit: Int = 50,
        query: String? = null,
    ): Page<Trip>
    suspend fun getTrip(accessToken: String, tripId: UUID): Trip
    suspend fun createTrip(accessToken: String, key: UUID, body: TripCreate): Trip
    suspend fun updateTrip(accessToken: String, tripId: UUID, body: TripPatch): Trip
    suspend fun updateTripPreparationItem(
        accessToken: String,
        tripId: UUID,
        itemId: UUID,
        body: PreparationItemPatch,
    ): PreparationItem
    suspend fun tripDateHistory(accessToken: String, tripId: UUID): List<TripDateChange>
    suspend fun archiveTrip(accessToken: String, tripId: UUID)
    suspend fun tasks(accessToken: String, cursor: String? = null, limit: Int = 50): Page<Task>
    suspend fun getTask(accessToken: String, taskId: UUID): Task
    suspend fun createTask(accessToken: String, key: UUID, body: TaskCreate): Task
    suspend fun updateTask(accessToken: String, taskId: UUID, body: TaskPatch): Task
    suspend fun cancelTask(accessToken: String, taskId: UUID)
    suspend fun shoppingList(
        accessToken: String,
        cursor: String? = null,
        limit: Int = 50,
    ): ShoppingList
    suspend fun addShoppingItem(accessToken: String, key: UUID, body: ShoppingItemCreate): ShoppingItem
    suspend fun updateShoppingItem(accessToken: String, itemId: UUID, body: ShoppingItemPatch): ShoppingItem
    suspend fun purchaseShoppingItem(accessToken: String, itemId: UUID): ShoppingItem
    suspend fun undoShoppingPurchase(accessToken: String, itemId: UUID): ShoppingItem
    suspend fun removeShoppingItem(accessToken: String, itemId: UUID)
    suspend fun reminders(accessToken: String, cursor: String? = null): Page<Reminder> =
        throw UnsupportedOperationException("reminders is not configured")
    suspend fun actOnReminder(
        accessToken: String,
        reminderId: UUID,
        idempotencyKey: UUID,
        body: ReminderAction,
    ): Reminder = throw UnsupportedOperationException("actOnReminder is not configured")
    suspend fun notificationPreferences(accessToken: String): NotificationPreferences =
        throw UnsupportedOperationException("notificationPreferences is not configured")
    suspend fun updateNotificationPreferences(
        accessToken: String,
        body: NotificationPreferences,
    ): NotificationPreferences =
        throw UnsupportedOperationException("updateNotificationPreferences is not configured")
    suspend fun registerPushDevice(
        accessToken: String,
        body: PushDeviceRegistration,
    ): PushDeviceRegistrationView =
        throw UnsupportedOperationException("registerPushDevice is not configured")
    suspend fun notificationHistory(
        accessToken: String,
        cursor: String? = null,
        notificationId: UUID? = null,
    ): Page<NotificationHistoryItem> =
        throw UnsupportedOperationException("notificationHistory is not configured")
    suspend fun recipeDrafts(accessToken: String, cursor: String? = null): Page<RecipeDraft> =
        throw UnsupportedOperationException("recipeDrafts is not configured")
    suspend fun updateRecipeDraft(
        accessToken: String,
        draftId: UUID,
        body: RecipePayload,
    ): RecipeDraft = throw UnsupportedOperationException("updateRecipeDraft is not configured")
    suspend fun confirmRecipeDraft(accessToken: String, draftId: UUID): Interaction =
        throw UnsupportedOperationException("confirmRecipeDraft is not configured")
    suspend fun retryRecipeDraft(accessToken: String, draftId: UUID): RecipeDraft =
        throw UnsupportedOperationException("retryRecipeDraft is not configured")
    suspend fun refreshRecipeDraft(accessToken: String, draftId: UUID): RecipeRefreshResult =
        throw UnsupportedOperationException("refreshRecipeDraft is not configured")
    suspend fun searchRecipes(
        accessToken: String,
        query: String,
        cursor: String? = null,
    ): Page<KitchenRecipeRef> =
        throw UnsupportedOperationException("searchRecipes is not configured")
    suspend fun searchMovies(
        accessToken: String,
        query: String,
        language: String = "ru-RU",
    ): List<MovieSearchResult> =
        throw UnsupportedOperationException("searchMovies is not configured")
    suspend fun createMovieConfirmation(
        accessToken: String,
        key: UUID,
        body: MovieSafeAddRequest,
    ): MovieConfirmation = throw UnsupportedOperationException("createMovieConfirmation is not configured")
    suspend fun resolveMovieConfirmation(
        accessToken: String,
        actionId: UUID,
        actionDigest: String,
    ): MovieConfirmation =
        throw UnsupportedOperationException("resolveMovieConfirmation is not configured")
    suspend fun cancelMovieConfirmation(accessToken: String, actionId: UUID): MovieConfirmation =
        throw UnsupportedOperationException("cancelMovieConfirmation is not configured")
    suspend fun googleConnect(accessToken: String): GoogleConnectResponse =
        throw UnsupportedOperationException("googleConnect is not configured")
    suspend fun redeemGoogleCallback(accessToken: String, code: String): GoogleConnectionDetail =
        throw UnsupportedOperationException("redeemGoogleCallback is not configured")
    suspend fun googleIntegrationStatus(accessToken: String): GoogleIntegrationStatus =
        throw UnsupportedOperationException("googleIntegrationStatus is not configured")
    suspend fun refreshGoogleCalendars(accessToken: String, connectionId: UUID): List<GoogleCalendar> =
        throw UnsupportedOperationException("refreshGoogleCalendars is not configured")
    suspend fun updateGoogleCalendarPermissions(
        accessToken: String,
        calendarId: UUID,
        body: GoogleCalendarPermissions,
    ): GoogleCalendar = throw UnsupportedOperationException("updateGoogleCalendarPermissions is not configured")
    suspend fun disconnectGoogleConnection(accessToken: String, connectionId: UUID): Unit =
        throw UnsupportedOperationException("disconnectGoogleConnection is not configured")
    suspend fun googleCalendarEvents(
        accessToken: String,
        calendarId: UUID,
        timeMin: OffsetDateTime,
        timeMax: OffsetDateTime,
        query: String? = null,
    ): List<GoogleCalendarEvent> =
        throw UnsupportedOperationException("googleCalendarEvents is not configured")
    suspend fun createGoogleCalendarAction(
        accessToken: String,
        idempotencyKey: UUID,
        body: GoogleCalendarActionCreate,
    ): GoogleCalendarAction =
        throw UnsupportedOperationException("createGoogleCalendarAction is not configured")
    suspend fun resolveGoogleCalendarAction(
        accessToken: String,
        actionId: UUID,
        actionDigest: String,
    ): GoogleCalendarAction =
        throw UnsupportedOperationException("resolveGoogleCalendarAction is not configured")
    suspend fun privacyUsage(accessToken: String): PrivacyUsage =
        throw UnsupportedOperationException("privacyUsage is not configured")
    suspend fun createPrivacyRequest(
        accessToken: String,
        idempotencyKey: UUID,
        body: PrivacyRequestCreate,
    ): PrivacyRequestView = throw UnsupportedOperationException("createPrivacyRequest is not configured")
    suspend fun privacyRequest(accessToken: String, requestId: UUID): PrivacyRequestView =
        throw UnsupportedOperationException("privacyRequest is not configured")
    suspend fun confirmPrivacyDeletion(
        accessToken: String,
        requestId: UUID,
        actionDigest: String,
    ): PrivacyRequestView = throw UnsupportedOperationException("confirmPrivacyDeletion is not configured")
    suspend fun downloadPrivacyExport(accessToken: String, requestId: UUID): ResponseBody =
        throw UnsupportedOperationException("downloadPrivacyExport is not configured")
}

private interface AuthService {
    @POST("api/v1/auth/enrollment-requests")
    suspend fun createEnrollment(
        @Header("Idempotency-Key") key: String,
        @Body body: EnrollmentCreateRequest,
    ): EnrollmentChallenge

    @GET("api/v1/auth/enrollment-requests/{id}/status")
    suspend fun enrollmentStatus(
        @Path("id") id: String,
        @Header("Authorization") bearer: String,
    ): EnrollmentStatusResponse

    @POST("api/v1/auth/enrollment-requests/{id}/cancel")
    suspend fun cancelEnrollment(
        @Path("id") id: String,
        @Header("Authorization") bearer: String,
    ): Response<Unit>

    @POST("api/v1/auth/session/refresh")
    suspend fun refresh(@Body body: RefreshRequest): DeviceSession

    @POST("api/v1/auth/logout")
    suspend fun logout(@Header("Authorization") bearer: String): Response<Unit>

    @GET("api/v1/auth/me")
    suspend fun me(@Header("Authorization") bearer: String): Me

    @Multipart
    @POST("api/v1/attachments")
    suspend fun upload(
        @Header("Authorization") bearer: String,
        @Header("Idempotency-Key") key: String,
        @Part("kind") kind: RequestBody,
        @Part file: MultipartBody.Part,
    ): Attachment

    @POST("api/v1/captures")
    suspend fun capture(
        @Header("Authorization") bearer: String,
        @Header("Idempotency-Key") key: String,
        @Body body: CaptureCreate,
    ): Capture

    @GET("api/v1/captures")
    suspend fun captures(
        @Header("Authorization") bearer: String,
        @Query("cursor") cursor: String?,
    ): Page<Capture>

    @GET("api/v1/captures/{captureId}")
    suspend fun getCapture(
        @Header("Authorization") bearer: String,
        @Path("captureId") captureId: String,
    ): Capture

    @GET("api/v1/conversations/current")
    suspend fun currentConversation(@Header("Authorization") bearer: String): Conversation

    @GET("api/v1/conversations/{conversationId}/messages")
    suspend fun messages(
        @Header("Authorization") bearer: String,
        @Path("conversationId") conversationId: String,
        @Query("cursor") cursor: String?,
        @Query("after_seq") afterSeq: Long?,
        @Query("limit") limit: Int,
    ): Page<Message>

    @GET("api/v1/interactions")
    suspend fun interactions(
        @Header("Authorization") bearer: String,
        @Query("status") status: String?,
        @Query("cursor") cursor: String?,
        @Query("limit") limit: Int,
    ): Page<Interaction>

    @POST("api/v1/interactions/{interactionId}/resolve")
    suspend fun resolveInteraction(
        @Header("Authorization") bearer: String,
        @Path("interactionId") interactionId: String,
        @Header("Idempotency-Key") idempotencyKey: String,
        @Body body: ResolveRequest,
    ): Interaction

    @GET("api/v1/search")
    suspend fun search(
        @Header("Authorization") bearer: String,
        @Query("q") q: String,
        @Query("created_after") createdAfter: String?,
        @Query("created_before") createdBefore: String?,
        @Query("status") status: String?,
        @Query("limit") limit: Int,
        @Query("cursor") cursor: String?,
    ): Page<SearchHit>

    @GET("api/v1/knowledge/relationships")
    suspend fun relationshipSuggestions(
        @Header("Authorization") bearer: String,
        @Query("status") status: String,
        @Query("limit") limit: Int,
        @Query("cursor") cursor: String?,
    ): Page<RelationshipSuggestion>

    @POST("api/v1/knowledge/relationships/{relationshipId}/resolve")
    suspend fun resolveRelationship(
        @Header("Authorization") bearer: String,
        @Path("relationshipId") relationshipId: String,
        @Body body: RelationshipResolveRequest,
    ): RelationshipSuggestion

    @POST("api/v1/knowledge/relationships/{relationshipId}/undo")
    suspend fun undoRelationship(
        @Header("Authorization") bearer: String,
        @Path("relationshipId") relationshipId: String,
    ): RelationshipSuggestion

    @GET("api/v1/families/current/members")
    suspend fun familyMembers(@Header("Authorization") bearer: String): List<FamilyMember>

    @GET("api/v1/ideas")
    suspend fun ideas(
        @Header("Authorization") bearer: String,
        @Query("cursor") cursor: String?,
        @Query("limit") limit: Int,
        @Query("q") query: String?,
    ): Page<Idea>

    @GET("api/v1/ideas/{ideaId}")
    suspend fun getIdea(
        @Header("Authorization") bearer: String,
        @Path("ideaId") ideaId: String,
    ): Idea

    @POST("api/v1/ideas")
    suspend fun createIdea(
        @Header("Authorization") bearer: String,
        @Header("Idempotency-Key") key: String,
        @Body body: IdeaCreate,
    ): Idea

    @PATCH("api/v1/ideas/{ideaId}")
    suspend fun updateIdea(
        @Header("Authorization") bearer: String,
        @Path("ideaId") ideaId: String,
        @Body body: IdeaPatch,
    ): Idea

    @DELETE("api/v1/ideas/{ideaId}")
    suspend fun archiveIdea(
        @Header("Authorization") bearer: String,
        @Path("ideaId") ideaId: String,
    ): Response<Unit>

    @GET("api/v1/trips")
    suspend fun trips(
        @Header("Authorization") bearer: String,
        @Query("cursor") cursor: String?,
        @Query("limit") limit: Int,
        @Query("q") query: String?,
    ): Page<Trip>

    @GET("api/v1/trips/{tripId}")
    suspend fun getTrip(
        @Header("Authorization") bearer: String,
        @Path("tripId") tripId: String,
    ): Trip

    @POST("api/v1/trips")
    suspend fun createTrip(
        @Header("Authorization") bearer: String,
        @Header("Idempotency-Key") key: String,
        @Body body: TripCreate,
    ): Trip

    @PATCH("api/v1/trips/{tripId}")
    suspend fun updateTrip(
        @Header("Authorization") bearer: String,
        @Path("tripId") tripId: String,
        @Body body: TripPatch,
    ): Trip

    @PATCH("api/v1/trips/{tripId}/preparation/{itemId}")
    suspend fun updateTripPreparationItem(
        @Header("Authorization") bearer: String,
        @Path("tripId") tripId: String,
        @Path("itemId") itemId: String,
        @Body body: PreparationItemPatch,
    ): PreparationItem

    @GET("api/v1/trips/{tripId}/history")
    suspend fun tripDateHistory(
        @Header("Authorization") bearer: String,
        @Path("tripId") tripId: String,
    ): List<TripDateChange>

    @DELETE("api/v1/trips/{tripId}")
    suspend fun archiveTrip(
        @Header("Authorization") bearer: String,
        @Path("tripId") tripId: String,
    ): Response<Unit>

    @GET("api/v1/tasks")
    suspend fun tasks(
        @Header("Authorization") bearer: String,
        @Query("cursor") cursor: String?,
        @Query("limit") limit: Int,
    ): Page<Task>

    @GET("api/v1/tasks/{taskId}")
    suspend fun getTask(
        @Header("Authorization") bearer: String,
        @Path("taskId") taskId: String,
    ): Task

    @POST("api/v1/tasks")
    suspend fun createTask(
        @Header("Authorization") bearer: String,
        @Header("Idempotency-Key") key: String,
        @Body body: TaskCreate,
    ): Task

    @PATCH("api/v1/tasks/{taskId}")
    suspend fun updateTask(
        @Header("Authorization") bearer: String,
        @Path("taskId") taskId: String,
        @Body body: TaskPatch,
    ): Task

    @DELETE("api/v1/tasks/{taskId}")
    suspend fun cancelTask(
        @Header("Authorization") bearer: String,
        @Path("taskId") taskId: String,
    ): Response<Unit>

    @GET("api/v1/shopping")
    suspend fun shoppingList(
        @Header("Authorization") bearer: String,
        @Query("cursor") cursor: String?,
        @Query("limit") limit: Int,
    ): ShoppingList

    @POST("api/v1/shopping/items")
    suspend fun addShoppingItem(
        @Header("Authorization") bearer: String,
        @Header("Idempotency-Key") key: String,
        @Body body: ShoppingItemCreate,
    ): ShoppingItem

    @PATCH("api/v1/shopping/items/{itemId}")
    suspend fun updateShoppingItem(
        @Header("Authorization") bearer: String,
        @Path("itemId") itemId: String,
        @Body body: ShoppingItemPatch,
    ): ShoppingItem

    @POST("api/v1/shopping/items/{itemId}/purchase")
    suspend fun purchaseShoppingItem(
        @Header("Authorization") bearer: String,
        @Path("itemId") itemId: String,
    ): ShoppingItem

    @POST("api/v1/shopping/items/{itemId}/undo")
    suspend fun undoShoppingPurchase(
        @Header("Authorization") bearer: String,
        @Path("itemId") itemId: String,
    ): ShoppingItem

    @DELETE("api/v1/shopping/items/{itemId}")
    suspend fun removeShoppingItem(
        @Header("Authorization") bearer: String,
        @Path("itemId") itemId: String,
    ): Response<Unit>

    @GET("api/v1/reminders")
    suspend fun reminders(
        @Header("Authorization") bearer: String,
        @Query("cursor") cursor: String?,
        @Query("limit") limit: Int,
    ): Page<Reminder>

    @POST("api/v1/reminders/{reminderId}/actions")
    suspend fun actOnReminder(
        @Header("Authorization") bearer: String,
        @Path("reminderId") reminderId: String,
        @Header("Idempotency-Key") key: String,
        @Body body: ReminderAction,
    ): Reminder

    @GET("api/v1/notifications/preferences")
    suspend fun notificationPreferences(@Header("Authorization") bearer: String): NotificationPreferences

    @PATCH("api/v1/notifications/preferences")
    suspend fun updateNotificationPreferences(
        @Header("Authorization") bearer: String,
        @Body body: NotificationPreferences,
    ): NotificationPreferences

    @PUT("api/v1/notifications/device-token")
    suspend fun registerPushDevice(
        @Header("Authorization") bearer: String,
        @Body body: PushDeviceRegistration,
    ): PushDeviceRegistrationView

    @GET("api/v1/notifications")
    suspend fun notificationHistory(
        @Header("Authorization") bearer: String,
        @Query("cursor") cursor: String?,
        @Query("notification_id") notificationId: String?,
        @Query("limit") limit: Int,
    ): Page<NotificationHistoryItem>

    @GET("api/v1/recipe-drafts")
    suspend fun recipeDrafts(
        @Header("Authorization") bearer: String,
        @Query("cursor") cursor: String?,
        @Query("limit") limit: Int,
    ): Page<RecipeDraft>

    @PATCH("api/v1/recipe-drafts/{draftId}")
    suspend fun updateRecipeDraft(
        @Header("Authorization") bearer: String,
        @Path("draftId") draftId: String,
        @Body body: RecipePayload,
    ): RecipeDraft

    @POST("api/v1/recipe-drafts/{draftId}/confirm")
    suspend fun confirmRecipeDraft(
        @Header("Authorization") bearer: String,
        @Path("draftId") draftId: String,
    ): Interaction

    @POST("api/v1/recipe-drafts/{draftId}/retry")
    suspend fun retryRecipeDraft(
        @Header("Authorization") bearer: String,
        @Path("draftId") draftId: String,
    ): RecipeDraft

    @POST("api/v1/recipe-drafts/{draftId}/refresh")
    suspend fun refreshRecipeDraft(
        @Header("Authorization") bearer: String,
        @Path("draftId") draftId: String,
    ): RecipeRefreshResult

    @GET("api/v1/recipes/search")
    suspend fun searchRecipes(
        @Header("Authorization") bearer: String,
        @Query("q") query: String,
        @Query("cursor") cursor: String?,
    ): Page<KitchenRecipeRef>

    @GET("api/v1/movies/search")
    suspend fun searchMovies(
        @Header("Authorization") bearer: String,
        @Query("q") query: String,
        @Query("language") language: String,
    ): List<MovieSearchResult>

    @POST("api/v1/movies/confirmations")
    suspend fun createMovieConfirmation(
        @Header("Authorization") bearer: String,
        @Header("Idempotency-Key") key: String,
        @Body body: MovieSafeAddRequest,
    ): MovieConfirmation

    @POST("api/v1/movies/confirmations/{actionId}/resolve")
    suspend fun resolveMovieConfirmation(
        @Header("Authorization") bearer: String,
        @Path("actionId") actionId: String,
        @Body body: MovieConfirmationResolve,
    ): MovieConfirmation

    @DELETE("api/v1/movies/confirmations/{actionId}")
    suspend fun cancelMovieConfirmation(
        @Header("Authorization") bearer: String,
        @Path("actionId") actionId: String,
    ): MovieConfirmation

    @POST("api/v1/integrations/google/connect")
    suspend fun googleConnect(@Header("Authorization") bearer: String): GoogleConnectResponse

    @POST("api/v1/integrations/google/callback/redeem")
    suspend fun redeemGoogleCallback(
        @Header("Authorization") bearer: String,
        @Body body: GoogleCallbackRedemption,
    ): GoogleConnectionDetail

    @GET("api/v1/integrations/google/status")
    suspend fun googleIntegrationStatus(
        @Header("Authorization") bearer: String,
    ): GoogleIntegrationStatus

    @POST("api/v1/integrations/google/connections/{connectionId}/refresh-calendars")
    suspend fun refreshGoogleCalendars(
        @Header("Authorization") bearer: String,
        @Path("connectionId") connectionId: String,
    ): List<GoogleCalendar>

    @PATCH("api/v1/integrations/google/calendars/{calendarId}")
    suspend fun updateGoogleCalendarPermissions(
        @Header("Authorization") bearer: String,
        @Path("calendarId") calendarId: String,
        @Body body: GoogleCalendarPermissions,
    ): GoogleCalendar

    @DELETE("api/v1/integrations/google/connections/{connectionId}")
    suspend fun disconnectGoogleConnection(
        @Header("Authorization") bearer: String,
        @Path("connectionId") connectionId: String,
    ): Response<Unit>

    @GET("api/v1/integrations/google/calendars/{calendarId}/events")
    suspend fun googleCalendarEvents(
        @Header("Authorization") bearer: String,
        @Path("calendarId") calendarId: String,
        @Query("time_min") timeMin: String,
        @Query("time_max") timeMax: String,
        @Query("q") query: String?,
    ): List<GoogleCalendarEvent>

    @POST("api/v1/integrations/google/calendar-actions")
    suspend fun createGoogleCalendarAction(
        @Header("Authorization") bearer: String,
        @Header("Idempotency-Key") key: String,
        @Body body: GoogleCalendarActionCreate,
    ): GoogleCalendarAction

    @POST("api/v1/integrations/google/calendar-actions/{actionId}/resolve")
    suspend fun resolveGoogleCalendarAction(
        @Header("Authorization") bearer: String,
        @Path("actionId") actionId: String,
        @Body body: GoogleCalendarActionResolve,
    ): GoogleCalendarAction

    @GET("api/v1/privacy/usage")
    suspend fun privacyUsage(@Header("Authorization") bearer: String): PrivacyUsage

    @POST("api/v1/privacy/requests")
    suspend fun createPrivacyRequest(
        @Header("Authorization") bearer: String,
        @Header("Idempotency-Key") key: String,
        @Body body: PrivacyRequestCreate,
    ): PrivacyRequestView

    @GET("api/v1/privacy/requests/{requestId}")
    suspend fun privacyRequest(
        @Header("Authorization") bearer: String,
        @Path("requestId") requestId: String,
    ): PrivacyRequestView

    @POST("api/v1/privacy/requests/{requestId}/confirm")
    suspend fun confirmPrivacyDeletion(
        @Header("Authorization") bearer: String,
        @Path("requestId") requestId: String,
        @Body body: PrivacyRequestConfirm,
    ): PrivacyRequestView

    @Streaming
    @GET("api/v1/privacy/requests/{requestId}/download")
    suspend fun downloadPrivacyExport(
        @Header("Authorization") bearer: String,
        @Path("requestId") requestId: String,
    ): ResponseBody
}

class RetrofitAuthApi(baseUrl: String, httpClient: OkHttpClient = OkHttpClient()) : AuthApi {
    private val service: AuthService = Retrofit.Builder()
        .baseUrl(if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/")
        .client(httpClient)
        .addConverterFactory(ApiJson.lenient.asConverterFactory("application/json".toMediaType()))
        .build()
        .create(AuthService::class.java)

    override suspend fun createEnrollment(idempotencyKey: UUID, body: EnrollmentCreateRequest) =
        call { service.createEnrollment(idempotencyKey.toString(), body) }

    override suspend fun enrollmentStatus(requestId: UUID, pollingToken: String) =
        call { service.enrollmentStatus(requestId.toString(), bearer(pollingToken)) }

    override suspend fun cancelEnrollment(requestId: UUID, pollingToken: String) =
        call { service.cancelEnrollment(requestId.toString(), bearer(pollingToken)).orThrow() }

    override suspend fun refresh(refreshToken: String) =
        call { service.refresh(RefreshRequest(refreshToken)) }

    override suspend fun logout(accessToken: String) =
        call { service.logout(bearer(accessToken)).orThrow() }

    override suspend fun me(accessToken: String) = call { service.me(bearer(accessToken)) }

    override suspend fun getCapture(accessToken: String, captureId: UUID) =
        call { service.getCapture(bearer(accessToken), captureId.toString()) }

    suspend fun upload(accessToken: String, key: String, kind: RequestBody, file: MultipartBody.Part) =
        call { service.upload(bearer(accessToken), key, kind, file) }

    suspend fun capture(accessToken: String, key: String, body: CaptureCreate) =
        call { service.capture(bearer(accessToken), key, body) }

    suspend fun captures(accessToken: String, cursor: String?) =
        call { service.captures(bearer(accessToken), cursor) }

    override suspend fun currentConversation(accessToken: String) =
        call { service.currentConversation(bearer(accessToken)) }

    override suspend fun messages(
        accessToken: String,
        conversationId: UUID,
        cursor: String?,
        afterSeq: Long?,
        limit: Int,
    ) = call {
        service.messages(bearer(accessToken), conversationId.toString(), cursor, afterSeq, limit)
    }

    override suspend fun interactions(
        accessToken: String,
        status: String?,
        cursor: String?,
        limit: Int,
    ) = call { service.interactions(bearer(accessToken), status, cursor, limit) }

    override suspend fun resolveInteraction(
        accessToken: String,
        interactionId: UUID,
        idempotencyKey: UUID,
        body: ResolveRequest,
    ) = call {
        service.resolveInteraction(
            bearer(accessToken),
            interactionId.toString(),
            idempotencyKey.toString(),
            body,
        )
    }

    override suspend fun search(
        accessToken: String,
        q: String,
        createdAfter: Instant?,
        createdBefore: Instant?,
        status: CaptureStatus?,
        limit: Int,
        cursor: String?,
    ) = call {
        service.search(
            bearer(accessToken),
            q,
            createdAfter?.toString(),
            createdBefore?.toString(),
            status?.wireValue(),
            limit,
            cursor,
        )
    }

    override suspend fun relationshipSuggestions(
        accessToken: String,
        status: String,
        limit: Int,
        cursor: String?,
    ) = call { service.relationshipSuggestions(bearer(accessToken), status, limit, cursor) }

    override suspend fun resolveRelationship(
        accessToken: String,
        relationshipId: UUID,
        decision: RelationshipDecision,
    ) = call {
        service.resolveRelationship(
            bearer(accessToken),
            relationshipId.toString(),
            RelationshipResolveRequest(decision),
        )
    }

    override suspend fun undoRelationship(accessToken: String, relationshipId: UUID) =
        call { service.undoRelationship(bearer(accessToken), relationshipId.toString()) }

    override suspend fun familyMembers(accessToken: String) =
        call { service.familyMembers(bearer(accessToken)) }

    override suspend fun ideas(accessToken: String, cursor: String?, limit: Int, query: String?) =
        call { service.ideas(bearer(accessToken), cursor, limit, query) }

    override suspend fun getIdea(accessToken: String, ideaId: UUID) =
        call { service.getIdea(bearer(accessToken), ideaId.toString()) }

    override suspend fun createIdea(accessToken: String, key: UUID, body: IdeaCreate) =
        call { service.createIdea(bearer(accessToken), key.toString(), body) }

    override suspend fun updateIdea(accessToken: String, ideaId: UUID, body: IdeaPatch) =
        call { service.updateIdea(bearer(accessToken), ideaId.toString(), body) }

    override suspend fun archiveIdea(accessToken: String, ideaId: UUID) =
        call { service.archiveIdea(bearer(accessToken), ideaId.toString()).orThrow() }

    override suspend fun trips(accessToken: String, cursor: String?, limit: Int, query: String?) =
        call { service.trips(bearer(accessToken), cursor, limit, query) }

    override suspend fun getTrip(accessToken: String, tripId: UUID) =
        call { service.getTrip(bearer(accessToken), tripId.toString()) }

    override suspend fun createTrip(accessToken: String, key: UUID, body: TripCreate) =
        call { service.createTrip(bearer(accessToken), key.toString(), body) }

    override suspend fun updateTrip(accessToken: String, tripId: UUID, body: TripPatch) =
        call { service.updateTrip(bearer(accessToken), tripId.toString(), body) }

    override suspend fun updateTripPreparationItem(
        accessToken: String,
        tripId: UUID,
        itemId: UUID,
        body: PreparationItemPatch,
    ) = call {
        service.updateTripPreparationItem(
            bearer(accessToken),
            tripId.toString(),
            itemId.toString(),
            body,
        )
    }

    override suspend fun tripDateHistory(accessToken: String, tripId: UUID) =
        call { service.tripDateHistory(bearer(accessToken), tripId.toString()) }

    override suspend fun archiveTrip(accessToken: String, tripId: UUID) =
        call { service.archiveTrip(bearer(accessToken), tripId.toString()).orThrow() }

    override suspend fun tasks(accessToken: String, cursor: String?, limit: Int) =
        call { service.tasks(bearer(accessToken), cursor, limit) }

    override suspend fun getTask(accessToken: String, taskId: UUID) =
        call { service.getTask(bearer(accessToken), taskId.toString()) }

    override suspend fun createTask(accessToken: String, key: UUID, body: TaskCreate) =
        call { service.createTask(bearer(accessToken), key.toString(), body) }

    override suspend fun updateTask(accessToken: String, taskId: UUID, body: TaskPatch) =
        call { service.updateTask(bearer(accessToken), taskId.toString(), body) }

    override suspend fun cancelTask(accessToken: String, taskId: UUID) =
        call { service.cancelTask(bearer(accessToken), taskId.toString()).orThrow() }

    override suspend fun shoppingList(accessToken: String, cursor: String?, limit: Int) =
        call { service.shoppingList(bearer(accessToken), cursor, limit) }

    override suspend fun addShoppingItem(accessToken: String, key: UUID, body: ShoppingItemCreate) =
        call { service.addShoppingItem(bearer(accessToken), key.toString(), body) }

    override suspend fun updateShoppingItem(
        accessToken: String,
        itemId: UUID,
        body: ShoppingItemPatch,
    ) = call { service.updateShoppingItem(bearer(accessToken), itemId.toString(), body) }

    override suspend fun purchaseShoppingItem(accessToken: String, itemId: UUID) =
        call { service.purchaseShoppingItem(bearer(accessToken), itemId.toString()) }

    override suspend fun undoShoppingPurchase(accessToken: String, itemId: UUID) =
        call { service.undoShoppingPurchase(bearer(accessToken), itemId.toString()) }

    override suspend fun removeShoppingItem(accessToken: String, itemId: UUID) =
        call { service.removeShoppingItem(bearer(accessToken), itemId.toString()).orThrow() }

    override suspend fun reminders(accessToken: String, cursor: String?) =
        call { service.reminders(bearer(accessToken), cursor, 50) }

    override suspend fun actOnReminder(
        accessToken: String,
        reminderId: UUID,
        idempotencyKey: UUID,
        body: ReminderAction,
    ) = call {
        service.actOnReminder(bearer(accessToken), reminderId.toString(), idempotencyKey.toString(), body)
    }

    override suspend fun notificationPreferences(accessToken: String) =
        call { service.notificationPreferences(bearer(accessToken)) }

    override suspend fun updateNotificationPreferences(
        accessToken: String,
        body: NotificationPreferences,
    ) = call { service.updateNotificationPreferences(bearer(accessToken), body) }

    override suspend fun registerPushDevice(
        accessToken: String,
        body: PushDeviceRegistration,
    ) = call { service.registerPushDevice(bearer(accessToken), body) }

    override suspend fun notificationHistory(
        accessToken: String,
        cursor: String?,
        notificationId: UUID?,
    ) = call {
        service.notificationHistory(
            bearer(accessToken),
            cursor,
            notificationId?.toString(),
            50,
        )
    }

    override suspend fun recipeDrafts(accessToken: String, cursor: String?) =
        call { service.recipeDrafts(bearer(accessToken), cursor, 50) }

    override suspend fun updateRecipeDraft(
        accessToken: String,
        draftId: UUID,
        body: RecipePayload,
    ) = call { service.updateRecipeDraft(bearer(accessToken), draftId.toString(), body) }

    override suspend fun confirmRecipeDraft(accessToken: String, draftId: UUID) =
        call { service.confirmRecipeDraft(bearer(accessToken), draftId.toString()) }

    override suspend fun retryRecipeDraft(accessToken: String, draftId: UUID) =
        call { service.retryRecipeDraft(bearer(accessToken), draftId.toString()) }

    override suspend fun refreshRecipeDraft(accessToken: String, draftId: UUID) =
        call { service.refreshRecipeDraft(bearer(accessToken), draftId.toString()) }

    override suspend fun searchRecipes(
        accessToken: String,
        query: String,
        cursor: String?,
    ) = call { service.searchRecipes(bearer(accessToken), query, cursor) }

    override suspend fun searchMovies(accessToken: String, query: String, language: String) =
        call { service.searchMovies(bearer(accessToken), query, language) }

    override suspend fun createMovieConfirmation(
        accessToken: String,
        key: UUID,
        body: MovieSafeAddRequest,
    ) = call { service.createMovieConfirmation(bearer(accessToken), key.toString(), body) }

    override suspend fun resolveMovieConfirmation(
        accessToken: String,
        actionId: UUID,
        actionDigest: String,
    ) = call {
        service.resolveMovieConfirmation(
            bearer(accessToken),
            actionId.toString(),
            MovieConfirmationResolve(actionDigest),
        )
    }

    override suspend fun cancelMovieConfirmation(accessToken: String, actionId: UUID) =
        call { service.cancelMovieConfirmation(bearer(accessToken), actionId.toString()) }

    override suspend fun googleConnect(accessToken: String) =
        call { service.googleConnect(bearer(accessToken)) }

    override suspend fun redeemGoogleCallback(accessToken: String, code: String) =
        call { service.redeemGoogleCallback(bearer(accessToken), GoogleCallbackRedemption(code)) }

    override suspend fun googleIntegrationStatus(accessToken: String) =
        call { service.googleIntegrationStatus(bearer(accessToken)) }

    override suspend fun refreshGoogleCalendars(accessToken: String, connectionId: UUID) =
        call { service.refreshGoogleCalendars(bearer(accessToken), connectionId.toString()) }

    override suspend fun updateGoogleCalendarPermissions(
        accessToken: String,
        calendarId: UUID,
        body: GoogleCalendarPermissions,
    ) = call {
        service.updateGoogleCalendarPermissions(bearer(accessToken), calendarId.toString(), body)
    }

    override suspend fun disconnectGoogleConnection(accessToken: String, connectionId: UUID) {
        call { service.disconnectGoogleConnection(bearer(accessToken), connectionId.toString()) }.orThrow()
    }

    override suspend fun googleCalendarEvents(
        accessToken: String,
        calendarId: UUID,
        timeMin: OffsetDateTime,
        timeMax: OffsetDateTime,
        query: String?,
    ) = call {
        service.googleCalendarEvents(
            bearer(accessToken),
            calendarId.toString(),
            timeMin.toString(),
            timeMax.toString(),
            query,
        )
    }

    override suspend fun createGoogleCalendarAction(
        accessToken: String,
        idempotencyKey: UUID,
        body: GoogleCalendarActionCreate,
    ) = call {
        service.createGoogleCalendarAction(
            bearer(accessToken),
            idempotencyKey.toString(),
            body,
        )
    }

    override suspend fun resolveGoogleCalendarAction(
        accessToken: String,
        actionId: UUID,
        actionDigest: String,
    ) = call {
        service.resolveGoogleCalendarAction(
            bearer(accessToken),
            actionId.toString(),
            GoogleCalendarActionResolve(actionDigest),
        )
    }

    override suspend fun privacyUsage(accessToken: String) =
        call { service.privacyUsage(bearer(accessToken)) }

    override suspend fun createPrivacyRequest(
        accessToken: String,
        idempotencyKey: UUID,
        body: PrivacyRequestCreate,
    ) = call {
        service.createPrivacyRequest(bearer(accessToken), idempotencyKey.toString(), body)
    }

    override suspend fun privacyRequest(accessToken: String, requestId: UUID) =
        call { service.privacyRequest(bearer(accessToken), requestId.toString()) }

    override suspend fun confirmPrivacyDeletion(
        accessToken: String,
        requestId: UUID,
        actionDigest: String,
    ) = call {
        service.confirmPrivacyDeletion(
            bearer(accessToken),
            requestId.toString(),
            PrivacyRequestConfirm(actionDigest),
        )
    }

    override suspend fun downloadPrivacyExport(accessToken: String, requestId: UUID) =
        call { service.downloadPrivacyExport(bearer(accessToken), requestId.toString()) }

    private fun bearer(token: String) = "Bearer $token"

    private fun CaptureStatus.wireValue() = when (this) {
        CaptureStatus.RECEIVED -> "received"
        CaptureStatus.PROCESSING -> "processing"
        CaptureStatus.PROCESSED -> "processed"
        CaptureStatus.NEEDS_REVIEW -> "needs_review"
        CaptureStatus.FAILED -> "failed"
    }

    private fun Response<Unit>.orThrow() {
        if (!isSuccessful) throw HttpException(this)
    }

    private suspend fun <T> call(block: suspend () -> T): T = try {
        block()
    } catch (e: HttpException) {
        val response = e.response()
        val code = response?.errorBody()?.string()?.let { body ->
            runCatching { ApiJson.lenient.decodeFromString<ErrorEnvelope>(body).error.code }.getOrNull()
        }
        val retryAfter = response?.headers()?.get("Retry-After")?.toLongOrNull()
        throw ApiException(e.code(), code, retryAfter)
    }
}
