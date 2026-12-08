package ru.miveralta.assistant

import android.content.Intent
import android.net.Uri

internal sealed interface GoogleOAuthCallback {
    data class Completion(val code: String) : GoogleOAuthCallback
    data object Failure : GoogleOAuthCallback
}

internal fun googleOAuthCallbackFromIntent(intent: Intent): GoogleOAuthCallback? {
    if (intent.action != Intent.ACTION_VIEW) return null
    val uri = intent.data ?: return null
    if (uri.scheme != "miveralta" || uri.host != "google-oauth" || !uri.path.isNullOrEmpty()) {
        return null
    }

    val codes = uri.getQueryParameters("code")
    if (uri.getQueryParameter("error") != null || codes.size != 1) {
        return GoogleOAuthCallback.Failure
    }
    val code = codes.single()
    return if (code.length in MIN_CALLBACK_CODE_LENGTH..MAX_CALLBACK_CODE_LENGTH) {
        GoogleOAuthCallback.Completion(code)
    } else {
        GoogleOAuthCallback.Failure
    }
}

internal fun consumeGoogleOAuthCallbackFromIntent(intent: Intent): GoogleOAuthCallback? {
    val callback = googleOAuthCallbackFromIntent(intent) ?: return null
    intent.data = null
    return callback
}

private const val MIN_CALLBACK_CODE_LENGTH = 8
private const val MAX_CALLBACK_CODE_LENGTH = 256
