package ru.miveralta.assistant.api

import java.io.IOException
import java.time.Instant
import java.util.UUID
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.MultipartBody
import okhttp3.RequestBody
import retrofit2.HttpException
import retrofit2.Response
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.GET
import retrofit2.http.Header
import retrofit2.http.Multipart
import retrofit2.http.POST
import retrofit2.http.Path
import retrofit2.http.Part
import retrofit2.http.Query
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
import ru.miveralta.assistant.api.model.Interaction
import ru.miveralta.assistant.api.model.Message
import ru.miveralta.assistant.api.model.Me
import ru.miveralta.assistant.api.model.Page
import ru.miveralta.assistant.api.model.RelationshipDecision
import ru.miveralta.assistant.api.model.RelationshipResolveRequest
import ru.miveralta.assistant.api.model.RelationshipSuggestion
import ru.miveralta.assistant.api.model.ResolveRequest
import ru.miveralta.assistant.api.model.SearchHit
import ru.miveralta.assistant.api.model.RefreshRequest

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
