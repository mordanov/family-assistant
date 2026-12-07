package ru.miveralta.assistant.ui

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
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import java.time.Instant
import java.time.temporal.ChronoUnit
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.ReminderAction

@Composable
internal fun NotificationsScreen(
    owner: java.util.UUID,
    viewModel: AppViewModel,
    modifier: Modifier = Modifier,
    onRequestPermission: () -> Unit,
) {
    val state by viewModel.notifications.collectAsState()
    val openedId by viewModel.notificationId.collectAsState()
    val scope = rememberCoroutineScope()
    LaunchedEffect(owner) { viewModel.refreshNotifications(owner) }

    LazyColumn(
        modifier = modifier.fillMaxSize(),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        state.error?.let { error ->
            item { Text(stringResource(R.string.notifications_error, error)) }
        }
        state.preferences?.let { preferences ->
            item {
                Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            Text(stringResource(R.string.notifications_push))
                            Switch(
                                checked = preferences.pushEnabled,
                                onCheckedChange = { enabled ->
                                    scope.launch {
                                        runCatching {
                                            viewModel.updateNotificationPreferences(
                                                owner,
                                                preferences.copy(pushEnabled = enabled),
                                            )
                                        }
                                    }
                                },
                            )
                        }
                        Text(stringResource(R.string.notifications_quiet_hours, preferences.timezone))
                        OutlinedButton(onClick = onRequestPermission) {
                            Text(stringResource(R.string.notifications_permission))
                        }
                    }
                }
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
        items(state.history, key = { it.id }) { item ->
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(Modifier.padding(16.dp)) {
                    Text(item.title)
                    Text("${item.status} · ${item.occurrenceAt}")
                    if (item.notificationId == openedId) {
                        Text(stringResource(R.string.notifications_opened))
                    }
                }
            }
        }
    }
}
