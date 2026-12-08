package ru.miveralta.assistant.ui

import android.net.Uri
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import java.util.UUID
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.GoogleCalendarEntry
import ru.miveralta.assistant.GoogleIntegrationError
import ru.miveralta.assistant.GoogleIntegrationNotice
import ru.miveralta.assistant.GoogleIntegrationUiState
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.GoogleConnection
import ru.miveralta.assistant.api.model.GoogleConnectionStatus
import ru.miveralta.assistant.api.model.GoogleProviderStatus

@Composable
internal fun GoogleIntegrationScreen(owner: UUID, viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val state by viewModel.googleIntegration.collectAsState()
    val scope = rememberCoroutineScope()
    val uriHandler = LocalUriHandler.current
    var disconnecting by remember { mutableStateOf<UUID?>(null) }

    LaunchedEffect(owner, state.owner, state.status, state.error) {
        if (state.owner != owner || (state.status == null && state.error == null)) {
            viewModel.refreshGoogleIntegration(owner)
        }
    }

    GoogleIntegrationScreenContent(
        state = state,
        modifier = modifier,
        onConnect = {
            scope.launch {
                val url = viewModel.startGoogleConnection(owner) ?: return@launch
                if (!isGoogleAuthorizationUrl(url)) {
                    viewModel.setGoogleIntegrationError(owner, GoogleIntegrationError.SERVER)
                    return@launch
                }
                runCatching { uriHandler.openUri(url) }
                    .onFailure {
                        viewModel.setGoogleIntegrationError(owner, GoogleIntegrationError.NETWORK)
                    }
            }
        },
        onRetry = { viewModel.refreshGoogleIntegration(owner) },
        onRefreshCalendars = { connectionId ->
            viewModel.refreshGoogleCalendars(owner, connectionId)
        },
        onSharingChanged = { entry, enabled ->
            viewModel.updateGoogleCalendarPermissions(
                owner,
                entry,
                sharingEnabled = enabled,
                actionsEnabled = entry.calendar.actionsEnabled,
            )
        },
        onActionsChanged = { entry, enabled ->
            viewModel.updateGoogleCalendarPermissions(
                owner,
                entry,
                sharingEnabled = entry.calendar.sharingEnabled,
                actionsEnabled = enabled,
            )
        },
        onDisconnect = { disconnecting = it },
    )

    disconnecting?.let { connectionId ->
        val connection = state.status?.connections?.firstOrNull { it.id == connectionId }
        val retryingRevocation = connection?.status == GoogleConnectionStatus.REVOCATION_PENDING
        AlertDialog(
            onDismissRequest = { disconnecting = null },
            title = {
                Text(
                    stringResource(
                        if (retryingRevocation) {
                            R.string.google_retry_disconnect_title
                        } else {
                            R.string.google_disconnect_title
                        },
                    ),
                )
            },
            text = {
                Text(
                    stringResource(
                        if (retryingRevocation) {
                            R.string.google_retry_disconnect_body
                        } else {
                            R.string.google_disconnect_body
                        },
                        connection?.email.orEmpty(),
                    ),
                )
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        disconnecting = null
                        viewModel.disconnectGoogleConnection(owner, connectionId)
                    },
                ) {
                    Text(
                        stringResource(
                            if (retryingRevocation) {
                                R.string.google_retry_disconnect
                            } else {
                                R.string.google_disconnect
                            },
                        ),
                    )
                }
            },
            dismissButton = {
                TextButton(onClick = { disconnecting = null }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
}

@Composable
internal fun GoogleIntegrationScreenContent(
    state: GoogleIntegrationUiState,
    modifier: Modifier = Modifier,
    onConnect: () -> Unit,
    onRetry: () -> Unit,
    onRefreshCalendars: (UUID) -> Unit,
    onSharingChanged: (GoogleCalendarEntry, Boolean) -> Unit,
    onActionsChanged: (GoogleCalendarEntry, Boolean) -> Unit,
    onDisconnect: (UUID) -> Unit,
) {
    val connections = state.status?.connections.orEmpty()
    LazyColumn(
        modifier = modifier.fillMaxSize(),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Column(
                Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(stringResource(R.string.google_integration_intro))
                state.status?.status?.let { status ->
                    Text(stringResource(status.label()))
                }
                state.error?.let { error ->
                    Text(stringResource(error.label()))
                    TextButton(onClick = onRetry) { Text(stringResource(R.string.domain_retry)) }
                }
                state.notice?.let { notice ->
                    if (notice == GoogleIntegrationNotice.CONNECTED) {
                        Text(stringResource(R.string.google_connected_notice))
                    }
                }
                if (state.loading) {
                    CircularProgressIndicator()
                    Text(stringResource(R.string.google_loading))
                }
                Button(
                    enabled = !state.loading && !state.startingAuthorization &&
                        state.status?.status != GoogleProviderStatus.NOT_CONFIGURED,
                    onClick = onConnect,
                ) {
                    Text(
                        stringResource(
                            if (state.startingAuthorization) {
                                R.string.google_connecting
                            } else {
                                R.string.google_connect
                            },
                        ),
                    )
                }
                if (state.status?.status == GoogleProviderStatus.NOT_CONFIGURED) {
                    Text(stringResource(R.string.google_not_configured))
                }
                if (!state.loading && connections.isEmpty()) {
                    Text(stringResource(R.string.google_no_connections))
                }
            }
        }
        items(connections, key = { it.id }) { connection ->
            GoogleConnectionCard(
                connection = connection,
                calendars = state.calendars.filter { it.connectionId == connection.id },
                busy = connection.id in state.busyConnectionIds,
                busyCalendarIds = state.busyCalendarIds,
                onRefreshCalendars = { onRefreshCalendars(connection.id) },
                onSharingChanged = onSharingChanged,
                onActionsChanged = onActionsChanged,
                onDisconnect = { onDisconnect(connection.id) },
                modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp),
            )
        }
    }
}

@Composable
private fun GoogleConnectionCard(
    connection: GoogleConnection,
    calendars: List<GoogleCalendarEntry>,
    busy: Boolean,
    busyCalendarIds: Set<UUID>,
    onRefreshCalendars: () -> Unit,
    onSharingChanged: (GoogleCalendarEntry, Boolean) -> Unit,
    onActionsChanged: (GoogleCalendarEntry, Boolean) -> Unit,
    onDisconnect: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Card(modifier) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(connection.email, style = MaterialTheme.typography.titleMedium)
            Text(stringResource(connection.status.label()))
            if (connection.status == GoogleConnectionStatus.CONNECTED) {
                TextButton(enabled = !busy, onClick = onRefreshCalendars) {
                    Text(stringResource(if (busy) R.string.google_loading else R.string.google_refresh_calendars))
                }
                calendars.forEach { entry ->
                    GoogleCalendarPermissionsRow(
                        entry = entry,
                        busy = entry.calendar.id in busyCalendarIds,
                        onSharingChanged = onSharingChanged,
                        onActionsChanged = onActionsChanged,
                    )
                }
            }
            if (connection.status != GoogleConnectionStatus.DISCONNECTED) {
                TextButton(enabled = !busy, onClick = onDisconnect) {
                    Text(
                        stringResource(
                            if (connection.status == GoogleConnectionStatus.REVOCATION_PENDING) {
                                R.string.google_retry_disconnect
                            } else {
                                R.string.google_disconnect
                            },
                        ),
                    )
                }
            }
        }
    }
}

@Composable
private fun GoogleCalendarPermissionsRow(
    entry: GoogleCalendarEntry,
    busy: Boolean,
    onSharingChanged: (GoogleCalendarEntry, Boolean) -> Unit,
    onActionsChanged: (GoogleCalendarEntry, Boolean) -> Unit,
) {
    val calendar = entry.calendar
    Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(calendar.summary, style = MaterialTheme.typography.titleSmall)
        Text(
            stringResource(
                R.string.google_calendar_details,
                stringResource(calendar.accessRole.label()),
                calendar.timezone ?: stringResource(R.string.google_timezone_unknown),
            ),
        )
        PermissionSwitch(
            label = stringResource(R.string.google_share_with_family),
            checked = calendar.sharingEnabled,
            enabled = !busy && calendar.accessRole in SHAREABLE_CALENDAR_ROLES,
            tag = "google-calendar-sharing-${calendar.id}",
            onCheckedChange = { onSharingChanged(entry, it) },
        )
        PermissionSwitch(
            label = stringResource(R.string.google_allow_actions),
            checked = calendar.actionsEnabled,
            enabled = !busy && calendar.canEnableActions,
            tag = "google-calendar-actions-${calendar.id}",
            onCheckedChange = { onActionsChanged(entry, it) },
        )
    }
}

@Composable
private fun PermissionSwitch(
    label: String,
    checked: Boolean,
    enabled: Boolean,
    tag: String,
    onCheckedChange: (Boolean) -> Unit,
) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(label, Modifier.weight(1f).padding(top = 12.dp))
        Switch(
            checked = checked,
            enabled = enabled,
            onCheckedChange = onCheckedChange,
            modifier = Modifier.testTag(tag).semantics { contentDescription = label },
        )
    }
}

private fun GoogleProviderStatus.label() = when (this) {
    GoogleProviderStatus.NOT_CONFIGURED -> R.string.google_status_not_configured
    GoogleProviderStatus.DISCONNECTED -> R.string.google_status_disconnected
    GoogleProviderStatus.CONNECTED -> R.string.google_status_connected
    GoogleProviderStatus.NEEDS_REAUTH -> R.string.google_status_needs_reauth
    GoogleProviderStatus.ERROR -> R.string.google_status_error
}

private fun GoogleConnectionStatus.label() = when (this) {
    GoogleConnectionStatus.CONNECTED -> R.string.google_status_connected
    GoogleConnectionStatus.NEEDS_REAUTH -> R.string.google_status_needs_reauth
    GoogleConnectionStatus.DISCONNECTED -> R.string.google_status_disconnected
    GoogleConnectionStatus.ERROR -> R.string.google_status_error
    GoogleConnectionStatus.REVOCATION_PENDING -> R.string.google_status_revocation_pending
}

private fun String.label() = when (this) {
    "owner" -> R.string.google_access_owner
    "writer" -> R.string.google_access_writer
    "reader" -> R.string.google_access_reader
    "freeBusyReader" -> R.string.google_access_free_busy
    else -> R.string.google_access_unknown
}

private fun GoogleIntegrationError.label() = when (this) {
    GoogleIntegrationError.NETWORK -> R.string.google_error_network
    GoogleIntegrationError.RATE_LIMITED -> R.string.google_error_rate_limited
    GoogleIntegrationError.AUTHORIZATION_FAILED -> R.string.google_error_authorization
    GoogleIntegrationError.CALLBACK_INVALID -> R.string.google_error_callback
    GoogleIntegrationError.SESSION_REQUIRED -> R.string.google_error_session
    GoogleIntegrationError.SERVER -> R.string.google_error_server
}

private fun isGoogleAuthorizationUrl(url: String): Boolean {
    val uri = Uri.parse(url)
    return uri.scheme == "https" &&
        uri.host == "accounts.google.com" &&
        (uri.port == -1 || uri.port == 443) &&
        uri.userInfo == null &&
        uri.fragment == null &&
        uri.path.orEmpty().startsWith("/o/oauth2/")
}

private val SHAREABLE_CALENDAR_ROLES = setOf("reader", "writer", "owner")
