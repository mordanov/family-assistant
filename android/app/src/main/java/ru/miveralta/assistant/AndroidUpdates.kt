package ru.miveralta.assistant

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.IOException
import java.util.concurrent.TimeUnit

@Serializable
internal data class AndroidRelease(
    @SerialName("version_code") val versionCode: Int,
    @SerialName("version_name") val versionName: String,
)

internal class AndroidUpdates(
    baseUrl: String,
    private val client: OkHttpClient = OkHttpClient.Builder()
        .followRedirects(false)
        .callTimeout(5, TimeUnit.SECONDS)
        .build(),
) {
    private val origin = baseUrl.toHttpUrlOrNull()?.takeIf { it.isHttps }
    val downloadUrl = origin?.resolve("/admin/miveralta-assistant.apk")

    fun availableAfter(installedVersionCode: Int): AndroidRelease? {
        val url = origin?.resolve("/admin/android-release.json") ?: return null
        return try {
            client.newCall(Request.Builder().url(url).build()).execute().use { response ->
                if (!response.isSuccessful) return null
                val body = response.peekBody(4097).bytes()
                if (body.size > 4096) return null
                json.decodeFromString<AndroidRelease>(body.decodeToString()).takeIf {
                    it.versionCode > installedVersionCode && it.versionCode > 0 &&
                        it.versionName.isNotBlank() && it.versionName.length <= 80
                }
            }
        } catch (_: IOException) {
            null
        } catch (_: SerializationException) {
            null
        }
    }

    private companion object {
        val json = Json { ignoreUnknownKeys = true }
    }
}
