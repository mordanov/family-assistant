package ru.miveralta.assistant

import android.content.Intent
import android.net.Uri
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
class GoogleOAuthCallbackTest {
    @Test
    fun acceptsOnlyTheExpectedCallbackAndReturnsItsOpaqueCode() {
        val intent = Intent(
            Intent.ACTION_VIEW,
            Uri.parse("miveralta://google-oauth?code=opaque-one-use-code"),
        )
        val callback = consumeGoogleOAuthCallbackFromIntent(intent)

        assertEquals(
            GoogleOAuthCallback.Completion("opaque-one-use-code"),
            callback,
        )
        assertNull(intent.data)
    }

    @Test
    fun callbackFailureDoesNotRetainProviderErrorText() {
        val intent = Intent(
            Intent.ACTION_VIEW,
            Uri.parse("miveralta://google-oauth?error=access_denied"),
        )
        val callback = consumeGoogleOAuthCallbackFromIntent(intent)

        assertEquals(GoogleOAuthCallback.Failure, callback)
        assertNull(intent.data)
    }

    @Test
    fun rejectsDuplicateCodesAndUnrelatedDeepLinks() {
        val duplicateIntent = Intent(
            Intent.ACTION_VIEW,
            Uri.parse("miveralta://google-oauth?code=first-code-value&code=second-code-value"),
        )
        val notificationIntent = Intent(
            Intent.ACTION_VIEW,
            Uri.parse("miveralta://notification/00000000-0000-0000-0000-000000000001"),
        )
        val duplicate = consumeGoogleOAuthCallbackFromIntent(duplicateIntent)
        val notification = consumeGoogleOAuthCallbackFromIntent(notificationIntent)

        assertEquals(GoogleOAuthCallback.Failure, duplicate)
        assertNull(notification)
        assertNull(duplicateIntent.data)
        assertEquals(
            "miveralta://notification/00000000-0000-0000-0000-000000000001",
            notificationIntent.data.toString(),
        )
    }
}
