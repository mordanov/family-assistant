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
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import java.time.OffsetDateTime
import java.time.ZoneId
import java.util.UUID
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.GoogleCalendarEntry
import ru.miveralta.assistant.GoogleIntegrationError
import ru.miveralta.assistant.GoogleIntegrationUiState
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.GoogleCalendarActionCreate
import ru.miveralta.assistant.api.model.GoogleCalendarActionOperation
import ru.miveralta.assistant.api.model.GoogleCalendarActionScope
import ru.miveralta.assistant.api.model.GoogleCalendarActionStatus
import ru.miveralta.assistant.api.model.GoogleCalendarEvent
import ru.miveralta.assistant.api.model.GoogleConnectionStatus

internal enum class CalendarFormOperation { CREATE, RESCHEDULE, CANCEL }

@Composable
internal fun CalendarScreen(owner: UUID, viewModel: AppViewModel, modifier: Modifier = Modifier) {
    val googleState by viewModel.googleIntegration.collectAsState()
    val actionState by viewModel.googleCalendarActions.collectAsState()
    var selectedCalendarId by remember(owner) { mutableStateOf<UUID?>(null) }
    var query by remember(owner) { mutableStateOf("") }
    var formOperation by remember(owner) { mutableStateOf<CalendarFormOperation?>(null) }
    var selectedEvent by remember(owner) { mutableStateOf<GoogleCalendarEvent?>(null) }
    var eventSummary by remember(owner) { mutableStateOf("") }
    var startAt by remember(owner) { mutableStateOf("") }
    var endAt by remember(owner) { mutableStateOf("") }
    var timezone by remember(owner) { mutableStateOf("") }
    var scope by remember(owner) { mutableStateOf(GoogleCalendarActionScope.OCCURRENCE) }
    var formError by remember(owner) { mutableStateOf(false) }
    var stageKey by remember(owner) { mutableStateOf(UUID.randomUUID()) }
    val timeRange = remember(owner) {
        val start = OffsetDateTime.now().minusDays(1)
        start to start.plusDays(30)
    }

    LaunchedEffect(owner, googleState.owner, googleState.status, googleState.error) {
        if (googleState.owner != owner ||
            (googleState.status == null && googleState.error == null)
        ) {
            viewModel.refreshGoogleIntegration(owner)
        }
    }

    val calendars = googleState.availableActionCalendars()
    LaunchedEffect(owner, calendars) {
        if (calendars.none { it.calendar.id == selectedCalendarId }) {
            selectedCalendarId = calendars.firstOrNull()?.calendar?.id
        }
    }
    LaunchedEffect(owner, selectedCalendarId) {
        selectedCalendarId?.let { calendarId ->
            viewModel.loadGoogleCalendarEvents(
                owner,
                calendarId,
                timeRange.first,
                timeRange.second,
                null,
            )
        }
    }
    LaunchedEffect(actionState.action?.status) {
        val state = actionState
        if (state.action?.status == GoogleCalendarActionStatus.SUCCEEDED &&
            state.owner == owner &&
            state.calendarId != null &&
            state.timeMin != null &&
            state.timeMax != null
        ) {
            viewModel.loadGoogleCalendarEvents(
                owner,
                state.calendarId,
                state.timeMin,
                state.timeMax,
                state.query,
            )
        }
    }

    val selectedCalendar = calendars.firstOrNull { it.calendar.id == selectedCalendarId }
    val reviewAction = actionState.action
    val reviewAccount = googleState.status?.connections
        ?.firstOrNull { account ->
            googleState.calendars.any {
                it.calendar.id == reviewAction?.calendar?.id && it.connectionId == account.id
            }
        }?.email.orEmpty()

    LazyColumn(
        modifier = modifier.fillMaxSize(),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Column(
                Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(stringResource(R.string.calendar_action_intro))
                googleState.error?.let { Text(stringResource(it.label())) }
                actionState.error?.let { Text(stringResource(it.label())) }
                if (googleState.loading || actionState.loadingEvents) {
                    CircularProgressIndicator()
                    Text(stringResource(R.string.calendar_action_loading))
                }
                if (calendars.isEmpty()) {
                    Text(stringResource(R.string.calendar_action_no_calendar))
                } else {
                    calendars.forEach { entry ->
                        val email = googleState.status?.connections
                            ?.firstOrNull { it.id == entry.connectionId }?.email.orEmpty()
                        OutlinedButton(
                            onClick = { selectedCalendarId = entry.calendar.id },
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Text(
                                if (entry.calendar.id == selectedCalendarId) {
                                    stringResource(
                                        R.string.calendar_action_selected,
                                        email,
                                        entry.calendar.summary,
                                    )
                                } else {
                                    stringResource(
                                        R.string.calendar_action_choose,
                                        email,
                                        entry.calendar.summary,
                                    )
                                },
                            )
                        }
                    }
                    selectedCalendar?.let { entry ->
                        OutlinedTextField(
                            value = query,
                            onValueChange = { query = it },
                            label = { Text(stringResource(R.string.calendar_action_query)) },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Button(
                            onClick = {
                                viewModel.loadGoogleCalendarEvents(
                                    owner,
                                    entry.calendar.id,
                                    timeRange.first,
                                    timeRange.second,
                                    query.trim().takeIf(String::isNotEmpty),
                                )
                            },
                            enabled = !actionState.loadingEvents,
                        ) {
                            Text(stringResource(R.string.calendar_action_search))
                        }
                        Button(
                            onClick = {
                                selectedEvent = null
                                formOperation = CalendarFormOperation.CREATE
                                eventSummary = ""
                                startAt = ""
                                endAt = ""
                                timezone = entry.calendar.timezone ?: ZoneId.systemDefault().id
                                scope = GoogleCalendarActionScope.OCCURRENCE
                                formError = false
                                stageKey = UUID.randomUUID()
                            },
                        ) {
                            Text(stringResource(R.string.calendar_action_create))
                        }
                    }
                }
            }
        }
        items(actionState.events, key = { it.eventId }) { event ->
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(
                    Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(event.summary, style = MaterialTheme.typography.titleMedium)
                    Text("${event.startAt} – ${event.endAt} (${event.timezone})")
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(
                            onClick = {
                                selectedEvent = event
                                formOperation = CalendarFormOperation.RESCHEDULE
                                eventSummary = event.summary
                                startAt = event.startAt.toString()
                                endAt = event.endAt.toString()
                                timezone = event.timezone
                                scope = GoogleCalendarActionScope.OCCURRENCE
                                formError = false
                                stageKey = UUID.randomUUID()
                            },
                        ) {
                            Text(stringResource(R.string.calendar_action_reschedule))
                        }
                        OutlinedButton(
                            onClick = {
                                selectedEvent = event
                                formOperation = CalendarFormOperation.CANCEL
                                eventSummary = event.summary
                                startAt = ""
                                endAt = ""
                                timezone = event.timezone
                                scope = GoogleCalendarActionScope.OCCURRENCE
                                formError = false
                                stageKey = UUID.randomUUID()
                            },
                        ) {
                            Text(stringResource(R.string.calendar_action_cancel_event))
                        }
                    }
                }
            }
        }
        if (!actionState.loadingEvents && actionState.events.isEmpty() && calendars.isNotEmpty()) {
            item {
                Text(
                    stringResource(R.string.calendar_action_no_events),
                    Modifier.padding(horizontal = 16.dp),
                )
            }
        }
        if (formOperation != null && selectedCalendar != null) {
            item {
                Column(
                    Modifier.fillMaxWidth().padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Text(
                        stringResource(
                            when (formOperation) {
                                CalendarFormOperation.CREATE -> R.string.calendar_action_create
                                CalendarFormOperation.RESCHEDULE -> R.string.calendar_action_reschedule
                                CalendarFormOperation.CANCEL -> R.string.calendar_action_cancel_event
                                null -> R.string.calendar_action_create
                            },
                        ),
                        style = MaterialTheme.typography.titleMedium,
                    )
                    if (formOperation != CalendarFormOperation.CANCEL) {
                        OutlinedTextField(
                            value = eventSummary,
                            onValueChange = { eventSummary = it },
                            label = { Text(stringResource(R.string.calendar_action_summary)) },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        OutlinedTextField(
                            value = startAt,
                            onValueChange = { startAt = it },
                            label = { Text(stringResource(R.string.calendar_action_start)) },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        OutlinedTextField(
                            value = endAt,
                            onValueChange = { endAt = it },
                            label = { Text(stringResource(R.string.calendar_action_end)) },
                            modifier = Modifier.fillMaxWidth(),
                        )
                        OutlinedTextField(
                            value = timezone,
                            onValueChange = { timezone = it },
                            label = { Text(stringResource(R.string.calendar_action_timezone)) },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    if (selectedEvent?.recurringEventId != null) {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(
                                onClick = { scope = GoogleCalendarActionScope.OCCURRENCE },
                            ) {
                                Text(stringResource(R.string.calendar_action_scope_occurrence))
                            }
                            OutlinedButton(
                                onClick = { scope = GoogleCalendarActionScope.SERIES },
                            ) {
                                Text(stringResource(R.string.calendar_action_scope_series))
                            }
                        }
                    }
                    if (formError) {
                        Text(stringResource(R.string.calendar_action_invalid_time))
                    }
                    Button(
                        enabled = !actionState.savingAction,
                        onClick = {
                            val target = selectedEvent
                            val request = runCatching {
                                buildCalendarActionRequest(
                                    calendarId = selectedCalendar.calendar.id,
                                    operation = formOperation ?: CalendarFormOperation.CREATE,
                                    event = target,
                                    summary = eventSummary,
                                    startAt = startAt,
                                    endAt = endAt,
                                    timezone = timezone,
                                    scope = scope,
                                )
                            }.getOrNull()
                            if (request == null) {
                                formError = true
                            } else {
                                formError = false
                                viewModel.stageGoogleCalendarAction(owner, stageKey, request)
                            }
                        },
                    ) {
                        Text(stringResource(R.string.calendar_action_create_review))
                    }
                }
            }
        }
    }

    reviewAction?.let { action ->
        CalendarActionReviewDialog(
            action = action,
            accountEmail = reviewAccount,
            saving = actionState.savingAction,
            onConfirm = { viewModel.resolveGoogleCalendarAction(owner) },
            onDismiss = {
                viewModel.dismissGoogleCalendarAction(owner)
                formOperation = null
                stageKey = UUID.randomUUID()
            },
        )
    }
}

internal fun buildCalendarActionRequest(
    calendarId: UUID,
    operation: CalendarFormOperation,
    event: GoogleCalendarEvent?,
    summary: String,
    startAt: String,
    endAt: String,
    timezone: String,
    scope: GoogleCalendarActionScope,
): GoogleCalendarActionCreate {
    val wireOperation = when (operation) {
        CalendarFormOperation.CREATE -> GoogleCalendarActionOperation.CREATE
        CalendarFormOperation.RESCHEDULE -> GoogleCalendarActionOperation.RESCHEDULE
        CalendarFormOperation.CANCEL -> GoogleCalendarActionOperation.CANCEL
    }
    if (operation != CalendarFormOperation.CREATE && event == null) {
        throw IllegalArgumentException("Select a calendar event first")
    }
    val times = if (operation == CalendarFormOperation.CANCEL) {
        null
    } else {
        require(operation != CalendarFormOperation.CREATE || summary.isNotBlank())
        val zone = ZoneId.of(timezone)
        val start = OffsetDateTime.parse(startAt)
        val end = OffsetDateTime.parse(endAt)
        require(start < end)
        require(zone.rules.getOffset(start.toInstant()) == start.offset)
        require(zone.rules.getOffset(end.toInstant()) == end.offset)
        start to end
    }
    return GoogleCalendarActionCreate(
        calendarId = calendarId,
        operation = wireOperation,
        eventId = event?.eventId,
        expectedEtag = event?.etag,
        scope = scope,
        summary = if (operation == CalendarFormOperation.CANCEL) {
            null
        } else {
            summary.trim().takeIf(String::isNotEmpty)
        },
        startAt = times?.first,
        endAt = times?.second,
        timezone = times?.let { timezone },
    )
}

private fun GoogleIntegrationUiState.availableActionCalendars(): List<GoogleCalendarEntry> {
    val connectedIds = status?.connections
        ?.filter { it.status == GoogleConnectionStatus.CONNECTED }
        ?.mapTo(mutableSetOf()) { it.id }
        .orEmpty()
    return calendars.filter {
        it.connectionId in connectedIds &&
            it.calendar.actionsEnabled &&
            it.calendar.canEnableActions
    }
}

private fun GoogleIntegrationError.label() = when (this) {
    GoogleIntegrationError.NETWORK -> R.string.google_error_network
    GoogleIntegrationError.RATE_LIMITED -> R.string.google_error_rate_limited
    GoogleIntegrationError.AUTHORIZATION_FAILED -> R.string.google_error_authorization
    GoogleIntegrationError.CALLBACK_INVALID -> R.string.google_error_callback
    GoogleIntegrationError.SESSION_REQUIRED -> R.string.google_error_session
    GoogleIntegrationError.SERVER -> R.string.google_error_server
}
