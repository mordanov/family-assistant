package ru.miveralta.assistant

import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.IOException

class AndroidUpdatesTest {
    @Test
    fun offersOnlyAReleaseNewerThanTheInstalledVersionCode() {
        val updates = updates("""{"version_code":124,"version_name":"0.1.124"}""")

        assertEquals("0.1.124", updates.availableAfter(123)?.versionName)
        assertNull(updates.availableAfter(124))
        assertNull(updates.availableAfter(125))
    }

    @Test
    fun oldServersInvalidMetadataAndNetworkFailuresDoNotInterruptStartup() {
        assertNull(updates("<html>Admin login</html>").availableAfter(123))
        assertNull(updates("""{"version_code":124,"version_name":""}""").availableAfter(123))
        assertNull(updates("""{"version_code":124,"version_name":"0.1.124"}""", 404).availableAfter(123))
        assertNull(updates(null).availableAfter(123))
    }

    @Test
    fun downloadLocationStaysOnTheConfiguredOrigin() {
        val updates = updates(
            """{"version_code":124,"version_name":"0.1.124","download_url":"https://other.example/update.apk"}""",
        )
        assertEquals(
            "https://assistant.example/admin/miveralta-assistant.apk",
            updates.downloadUrl?.toString(),
        )
        assertNull(AndroidUpdates("http://assistant.example/").downloadUrl)
    }

    private fun updates(body: String?, status: Int = 200): AndroidUpdates {
        val client = OkHttpClient.Builder().addInterceptor { chain ->
            if (body == null) throw IOException("offline")
            assertEquals("/admin/android-release.json", chain.request().url.encodedPath)
            Response.Builder()
                .request(chain.request())
                .protocol(Protocol.HTTP_1_1)
                .code(status)
                .message("Synthetic response")
                .body(body.toResponseBody("application/json".toMediaType()))
                .build()
        }.build()
        return AndroidUpdates("https://assistant.example/", client)
    }
}
