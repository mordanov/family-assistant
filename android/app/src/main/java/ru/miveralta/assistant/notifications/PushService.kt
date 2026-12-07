package ru.miveralta.assistant.notifications

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import androidx.core.app.NotificationManagerCompat
import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AssistantApplication
import ru.miveralta.assistant.MainActivity

class PushService : FirebaseMessagingService() {
    override fun onNewToken(token: String) {
        registerToken(token)
    }

    override fun onMessageReceived(message: RemoteMessage) {
        val deepLink = message.data["deep_link"] ?: return
        val uri = Uri.parse(deepLink)
        if (uri.scheme != "miveralta" || uri.host != "notification") return
        if (
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) return

        val manager = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            manager.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "Reminders", NotificationManager.IMPORTANCE_DEFAULT),
            )
        }
        val intent = Intent(this, MainActivity::class.java).apply {
            action = Intent.ACTION_VIEW
            data = uri
            flags = Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
        }
        val pendingIntent = PendingIntent.getActivity(
            this,
            uri.lastPathSegment?.hashCode() ?: 0,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Reminder")
            .setContentText("You have a reminder")
            .setAutoCancel(true)
            .setContentIntent(pendingIntent)
            .build()
        NotificationManagerCompat.from(this).notify(uri.lastPathSegment?.hashCode() ?: 0, notification)
    }

    private fun registerToken(token: String?) {
        val app = application as? AssistantApplication ?: return
        val session = app.sessions.session.value ?: return
        val permissionGranted = (
            Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED
        )
        val registration = pushRegistration(permissionGranted, token)
        if (registration.permission == "unknown") return
        CoroutineScope(SupervisorJob() + Dispatchers.IO).launch {
            runCatching {
                app.sessions.authorized(session.me.device.id) {
                    app.api.registerPushDevice(it, registration)
                }
            }
        }
    }

    private companion object {
        const val CHANNEL_ID = "reminders"
    }
}
