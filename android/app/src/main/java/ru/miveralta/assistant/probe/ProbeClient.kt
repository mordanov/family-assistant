package ru.miveralta.assistant.probe

import java.io.IOException
import java.util.UUID
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.HttpException
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import retrofit2.http.Body
import retrofit2.http.Header
import retrofit2.http.POST

@Serializable
data class ProbeRequest(@SerialName("probe_id") val probeId: String)

@Serializable
data class ProbeReceipt(
    @SerialName("probe_id") val probeId: String,
    @SerialName("persisted_at") val persistedAt: String,
)

@Serializable
data class ApiError(val code: String, val message: String, @SerialName("request_id") val requestId: String? = null)

@Serializable
data class ErrorEnvelope(val error: ApiError)

interface ProbeApi {
    @POST("api/v1/probe")
    suspend fun probe(@Header("Authorization") authorization: String, @Body body: ProbeRequest): ProbeReceipt
}

sealed interface ProbeResult {
    data class Success(val receipt: ProbeReceipt) : ProbeResult
    data class Failure(val message: String, val retryable: Boolean) : ProbeResult
}

class ProbeClient(baseUrl: String, httpClient: OkHttpClient = OkHttpClient()) {
    private val json = Json { ignoreUnknownKeys = true }
    private val api: ProbeApi = Retrofit.Builder()
        .baseUrl(if (baseUrl.endsWith("/")) baseUrl else "$baseUrl/")
        .client(httpClient)
        .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
        .build()
        .create(ProbeApi::class.java)

    suspend fun send(token: String, probeId: UUID): ProbeResult = try {
        ProbeResult.Success(api.probe("Bearer $token", ProbeRequest(probeId.toString())))
    } catch (e: HttpException) {
        val serverMessage = e.response()?.errorBody()?.string()?.let { body ->
            runCatching { json.decodeFromString<ErrorEnvelope>(body).error }.getOrNull()
        }
        val detail = serverMessage?.let { " (${it.message}; request ${it.requestId})" } ?: ""
        when (e.code()) {
            401, 403 -> ProbeResult.Failure("The probe credential was rejected$detail", retryable = false)
            in 500..599 -> ProbeResult.Failure("The server is unavailable, try again$detail", retryable = true)
            else -> ProbeResult.Failure("Request failed with HTTP ${e.code()}$detail", retryable = false)
        }
    } catch (e: IOException) {
        ProbeResult.Failure("Can't reach the server. Check the connection and try again.", retryable = true)
    }
}
