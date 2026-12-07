package ru.miveralta.assistant.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId
import java.time.temporal.ChronoUnit
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.NotificationOpenEvent
import ru.miveralta.assistant.R
import ru.miveralta.assistant.NotificationTargetStatus
import ru.miveralta.assistant.notificationTargetStatus
import ru.miveralta.assistant.api.model.NotificationPreferences
import ru.miveralta.assistant.api.model.ReminderAction

@Composable
internal fun NotificationPreferencesCard(
    preferences: NotificationPreferences,
    permissionGranted: Boolean,
    onSave: (NotificationPreferences) -> Unit,
    onRequestPermission: () -> Unit,
) {
    var pushEnabled by remember(preferences) { mutableStateOf(preferences.pushEnabled) }
    var timezone by remember(preferences) { mutableStateOf(preferences.timezone) }
    var quietStart by remember(preferences) { mutableStateOf(preferences.quietStart.orEmpty()) }
    var quietEnd by remember(preferences) { mutableStateOf(preferences.quietEnd.orEmpty()) }
    val valid = remember(timezone, quietStart, quietEnd) {
        runCatching { ZoneId.of(timezone) }.isSuccess &&
            (
                quietStart.isBlank() && quietEnd.isBlank() ||
                    quietStart.isNotBlank() && quietEnd.isNotBlank() &&
                    runCatching {
                        LocalTime.parse(quietStart) != LocalTime.parse(quietEnd)
                    }.getOrDefault(false)
                )
    }

    Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(stringResource(R.string.notifications_push))
                Switch(
                    modifier = Modifier.testTag("notification-push-switch"),
                    checked = pushEnabled,
                    onCheckedChange = { pushEnabled = it },
                )
            }
            if (!pushEnabled) {
                Text(stringResource(R.string.notifications_push_disabled))
            }
            if (!permissionGranted) {
                Text(stringResource(R.string.notifications_permission_denied))
            }
            OutlinedTextField(
                modifier = Modifier.fillMaxWidth().testTag("notification-timezone"),
                value = timezone,
                onValueChange = { timezone = it },
                label = { Text(stringResource(R.string.notifications_timezone)) },
                singleLine = true,
            )
            OutlinedTextField(
                modifier = Modifier.fillMaxWidth().testTag("notification-quiet-start"),
                value = quietStart,
                onValueChange = { quietStart = it },
                label = { Text(stringResource(R.string.notifications_quiet_start)) },
                singleLine = true,
            )
            OutlinedTextField(
                modifier = Modifier.fillMaxWidth().testTag("notification-quiet-end"),
                value = quietEnd,
                onValueChange = { quietEnd = it },
                label = { Text(stringResource(R.string.notifications_quiet_end)) },
                singleLine = true,
            )
            OutlinedButton(onClick = onRequestPermission) {
                Text(stringResource(R.string.notifications_permission))
            }
            Button(
                modifier = Modifier.testTag("notification-preferences-save"),
                enabled = valid,
                onClick = {
                    onSave(
                        NotificationPreferences(
                            pushEnabled = pushEnabled,
                            timezone = timezone.trim(),
                            quietStart = quietStart.takeIf(String::isNotBlank)?.let {
                                LocalTime.parse(it).toString()
                            },
                            quietEnd = quietEnd.takeIf(String::isNotBlank)?.let {
                                LocalTime.parse(it).toString()
                            },
                        ),
                    )
                },
            ) {
                Text(stringResource(R.string.notifications_save_preferences))
            }
        }
    }
}

@Composable
internal fun NotificationTargetNotice(status: NotificationTargetStatus) {
    when (status) {
        NotificationTargetStatus.FOUND ->
            Text(stringResource(R.string.notifications_opened), Modifier.padding(horizontal = 16.dp))
        NotificationTargetStatus.NOT_FOUND ->
            Text(
                stringResource(R.string.notifications_target_not_found),
                Modifier.padding(horizontal = 16.dp),
            )
        NotificationTargetStatus.NONE, NotificationTargetStatus.LOADING -> Unit
    }
}

@Composable
internal fun NotificationRefreshEffect(
    owner: java.util.UUID,
    notificationEvent: NotificationOpenEvent?,
    refresh: (java.util.UUID, java.util.UUID?) -> Unit,
) {
    LaunchedEffect(owner, notificationEvent?.sequence) {
        refresh(owner, notificationEvent?.notificationId)
    }
}

@Composable
internal fun NotificationsScreen(
    owner: java.util.UUID,
    viewModel: AppViewModel,
    modifier: Modifier = Modifier,
    onRequestPermission: () -> Unit,
) {
    val state by viewModel.notifications.collectAsState()
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val permissionGranted = Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU ||
        ContextCompat.checkSelfPermission(
            context,
            Manifest.permission.POST_NOTIFICATIONS,
        ) == PackageManager.PERMISSION_GRANTED
    val notificationEvent by viewModel.notificationOpenEvent.collectAsState()
    NotificationRefreshEffect(owner, notificationEvent) { targetOwner, targetId ->
        viewModel.refreshNotifications(targetOwner, targetId)
    }

    LazyColumn(
        modifier = modifier.fillMaxSize(),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        state.error?.let { error ->
            item { Text(stringResource(R.string.notifications_error, error)) }
        }
        state.preferences?.let { preferences ->
            item {
                NotificationPreferencesCard(
                    preferences = preferences,
                    permissionGranted = permissionGranted,
                    onSave = { updated ->
                        scope.launch {
                            runCatching {
                                viewModel.updateNotificationPreferences(owner, updated)
                            }
                        }
                    },
                    onRequestPermission = onRequestPermission,
                )
            }
        }
        item {
            Text(
                stringResource(R.string.reminders_title),
                Modifier.padding(horizontal = 16.dp),
            )
        }
        items(state.reminders, key = { it.id }) { reminder ->
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(reminder.title)
                    Text("${reminder.dueAt} (${reminder.timezone})")
                    Text(
                        if (reminder.recipientType == "member") {
                            stringResource(R.string.reminder_just_me)
                        } else {
                            stringResource(R.string.reminder_family)
                        },
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = {
                            scope.launch {
                                runCatching {
                                    viewModel.actOnReminder(
                                        owner,
                                        reminder.id,
                                        ReminderAction(
                                            action = "snooze",
                                            snoozeUntil = Instant.now().plus(15, ChronoUnit.MINUTES),
                                        ),
                                    )
                                }
                            }
                        }) { Text(stringResource(R.string.reminder_snooze)) }
                        OutlinedButton(onClick = {
                            scope.launch {
                                runCatching {
                                    viewModel.actOnReminder(
                                        owner,
                                        reminder.id,
                                        ReminderAction(action = "dismiss"),
                                    )
                                }
                            }
                        }) { Text(stringResource(R.string.reminder_dismiss)) }
                        Button(onClick = {
                            scope.launch {
                                runCatching {
                                    viewModel.actOnReminder(
                                        owner,
                                        reminder.id,
                                        ReminderAction(action = "complete"),
                                    )
                                }
                            }
                        }) { Text(stringResource(R.string.reminder_complete)) }
                    }
                }
            }
        }
        item {
            HorizontalDivider(Modifier.padding(horizontal = 16.dp))
            Text(
                stringResource(R.string.notifications_history),
                Modifier.padding(horizontal = 16.dp, vertical = 8.dp),
            )
        }
        val targetStatus = notificationTargetStatus(
            state.targetNotificationId,
            state.history,
            loading = state.loading,
            loaded = state.historyLoaded,
        )
        if (targetStatus == NotificationTargetStatus.FOUND ||
            targetStatus == NotificationTargetStatus.NOT_FOUND
        ) {
            item { NotificationTargetNotice(targetStatus) }
        }
        items(state.history, key = { it.id }) { item ->
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(Modifier.padding(16.dp)) {
                    Text(item.title)
                    Text("${item.status} · ${item.occurrenceAt}")
                }
            }
        }
    }
}
