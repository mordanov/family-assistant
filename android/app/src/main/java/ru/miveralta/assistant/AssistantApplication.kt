package ru.miveralta.assistant

import android.app.Application
import ru.miveralta.assistant.api.RetrofitAuthApi
import ru.miveralta.assistant.capture.CaptureRepository
import ru.miveralta.assistant.conversation.ConversationRepository
import ru.miveralta.assistant.session.KeystoreSessionStore
import ru.miveralta.assistant.session.SessionManager

class AssistantApplication : Application() {
    internal val store by lazy { KeystoreSessionStore(this) }
    internal val api by lazy { RetrofitAuthApi(BuildConfig.API_BASE_URL) }
    internal val sessions by lazy { SessionManager(api, store) }
    internal val captures by lazy { CaptureRepository(this) }
    internal val conversations by lazy { ConversationRepository(api, sessions) }
}
