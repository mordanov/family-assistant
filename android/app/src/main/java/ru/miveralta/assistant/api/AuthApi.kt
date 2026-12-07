package ru.miveralta.assistant.api

import java.io.IOException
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
import ru.miveralta.assistant.api.model.Capture
import ru.miveralta.assistant.api.model.CaptureCreate
import ru.miveralta.assistant.api.model.DeviceSession
import ru.miveralta.assistant.api.model.EnrollmentChallenge
import ru.miveralta.assistant.api.model.EnrollmentCreateRequest
import ru.miveralta.assistant.api.model.EnrollmentStatusResponse
import ru.miveralta.assistant.api.model.ErrorEnvelope
import ru.miveralta.assistant.api.model.Me
import ru.miveralta.assistant.api.model.Page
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

    suspend fun upload(accessToken: String, key: String, kind: RequestBody, file: MultipartBody.Part) =
        call { service.upload(bearer(accessToken), key, kind, file) }

    suspend fun capture(accessToken: String, key: String, body: CaptureCreate) =
        call { service.capture(bearer(accessToken), key, body) }

    suspend fun captures(accessToken: String, cursor: String?) =
        call { service.captures(bearer(accessToken), cursor) }

    private fun bearer(token: String) = "Bearer $token"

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
