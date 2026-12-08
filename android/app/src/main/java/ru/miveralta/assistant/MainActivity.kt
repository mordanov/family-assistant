package ru.miveralta.assistant

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.res.stringResource
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.google.firebase.FirebaseApp
import com.google.firebase.messaging.FirebaseMessaging
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import ru.miveralta.assistant.notifications.SessionPushRegistrationAction
import ru.miveralta.assistant.notifications.pushRegistration
import ru.miveralta.assistant.notifications.sessionPushRegistrationAction
import ru.miveralta.assistant.ui.EnrollmentScreen
import ru.miveralta.assistant.ui.HomeScreen
import ru.miveralta.assistant.ui.PrivacyDeletionCompletionScreen

class MainActivity : ComponentActivity() {
    private val viewModel: AppViewModel by viewModels()
    private val notificationPermission = registerForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted -> registerPushDevice(granted) }

    override fun onCreate(savedInstanceState: Bundle?) {
        setTheme(R.style.Theme_Assistant)
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) receive(intent)
        setContent {
            MaterialTheme {
                Surface {
                    val session by viewModel.session.collectAsState()
                    val privacyState by viewModel.privacy.collectAsState()
                    val current = session
                    LaunchedEffect(current?.me?.device?.id) {
                        val permissionGranted =
                            Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
                                ContextCompat.checkSelfPermission(
                                    this@MainActivity,
                                    Manifest.permission.POST_NOTIFICATIONS,
                                ) == PackageManager.PERMISSION_GRANTED
                        when (
                            sessionPushRegistrationAction(
                                sessionAvailable = current != null,
                                permissionGranted = permissionGranted,
                            )
                        ) {
                            SessionPushRegistrationAction.NONE -> Unit
                            SessionPushRegistrationAction.REGISTER_DENIED -> registerPushDevice(
                                granted = false,
                            )
                            SessionPushRegistrationAction.FETCH_CURRENT_TOKEN -> registerPushDevice(
                                granted = true,
                            )
                        }
                    }
                    if (current == null) {
                        val deletionReport = privacyState.deletionConfirmed
                        if (deletionReport != null) {
                            PrivacyDeletionCompletionScreen(
                                report = deletionReport,
                                error = privacyState.error,
                                onDone = viewModel::acknowledgePrivacyDeletion,
                            )
                        } else {
                            val controller = remember { viewModel.enrollment() }
                            EnrollmentScreen(controller)
                        }
                    } else {
                        key(current.me.device.id) {
                            HomeScreen(
                                me = current.me,
                                viewModel = viewModel,
                                onLogout = viewModel::logout,
                                onRequestNotificationPermission = ::requestNotificationPermission,
                            )
                        }
                    }
                    if (!BuildConfig.DEBUG) AndroidUpdatePrompt()
                }
            }
        }
    }

    @Composable
    private fun AndroidUpdatePrompt() {
        val updates = remember { AndroidUpdates(BuildConfig.API_BASE_URL) }
        val uriHandler = LocalUriHandler.current
        var release by remember { mutableStateOf<AndroidRelease?>(null) }
        var dismissedVersion by rememberSaveable { mutableStateOf(0) }
        var downloadFailed by remember { mutableStateOf(false) }
        LaunchedEffect(updates) {
            release = withContext(Dispatchers.IO) { updates.availableAfter(BuildConfig.VERSION_CODE) }
        }
        val available = release?.takeIf { it.versionCode != dismissedVersion } ?: return
        val downloadUrl = updates.downloadUrl ?: return
        val dismiss = { dismissedVersion = available.versionCode }
        AlertDialog(
            onDismissRequest = dismiss,
            title = { Text(stringResource(R.string.android_update_title)) },
            text = {
                Text(
                    if (downloadFailed) stringResource(R.string.android_update_download_failed)
                    else stringResource(R.string.android_update_body, available.versionName),
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    try {
                        uriHandler.openUri(downloadUrl.toString())
                        dismiss()
                    } catch (_: IllegalArgumentException) {
                        downloadFailed = true
                    }
                }) { Text(stringResource(R.string.android_update_download)) }
            },
            dismissButton = {
                TextButton(onClick = dismiss) { Text(stringResource(R.string.android_update_later)) }
            },
        )
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        receive(intent)
    }

    private fun receive(intent: Intent) {
        if (viewModel.receiveGoogleOAuth(intent)) return
        if (viewModel.receiveNotification(intent)) return
        if (intent.action in setOf(Intent.ACTION_SEND, Intent.ACTION_SEND_MULTIPLE) && !viewModel.receiveShare(intent)) {
            Toast.makeText(this, R.string.capture_sign_in_to_share, Toast.LENGTH_LONG).show()
        }
    }

    private fun requestNotificationPermission() {
        if (
            Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) ==
            PackageManager.PERMISSION_GRANTED
        ) {
            registerPushDevice(true)
        } else {
            notificationPermission.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    private fun registerPushDevice(granted: Boolean) {
        val current = viewModel.session.value ?: return
        val app = application as AssistantApplication
        if (!granted) {
            sendRegistration(app, current.me.device.id, pushRegistration(false, null))
            return
        }
        if (FirebaseApp.getApps(this).isEmpty()) {
            sendRegistration(app, current.me.device.id, pushRegistration(true, null))
            return
        }
        FirebaseMessaging.getInstance().token.addOnSuccessListener { token ->
            sendRegistration(app, current.me.device.id, pushRegistration(true, token))
        }
    }

    private fun sendRegistration(
        app: AssistantApplication,
        owner: java.util.UUID,
        registration: ru.miveralta.assistant.api.model.PushDeviceRegistration,
    ) {
        lifecycleScope.launch {
            runCatching {
                app.sessions.authorized(owner) { app.api.registerPushDevice(it, registration) }
            }
        }
    }
}
