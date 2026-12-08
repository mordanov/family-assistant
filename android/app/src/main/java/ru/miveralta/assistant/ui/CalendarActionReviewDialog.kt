package ru.miveralta.assistant.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.GoogleCalendarAction
import ru.miveralta.assistant.api.model.GoogleCalendarActionOperation
import ru.miveralta.assistant.api.model.GoogleCalendarActionScope
import ru.miveralta.assistant.api.model.GoogleCalendarActionStatus

@Composable
internal fun CalendarActionReviewDialog(
    action: GoogleCalendarAction,
    accountEmail: String,
    saving: Boolean,
    onConfirm: () -> Unit,
    onDismiss: () -> Unit,
) {
    val unresolved = action.status in setOf(
        GoogleCalendarActionStatus.PENDING,
        GoogleCalendarActionStatus.OUTCOME_UNKNOWN,
    )
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.calendar_action_review_title)) },
        text = {
            Column(
                modifier = Modifier.fillMaxWidth()
                    .heightIn(max = 420.dp)
                    .verticalScroll(rememberScrollState()),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(stringResource(R.string.calendar_action_account, accountEmail))
                    Text(action.calendar.summary)
                    Text(
                        stringResource(
                            if (action.scope == GoogleCalendarActionScope.SERIES) {
                                R.string.calendar_action_scope_series
                            } else {
                                R.string.calendar_action_scope_occurrence
                            },
                        ),
                    )
                    action.messageResource()?.let { Text(stringResource(it)) }
                }
                action.beforeEvent?.let { before ->
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(stringResource(R.string.calendar_action_before))
                        Text(before.summary)
                        Text("${before.startAt} – ${before.endAt} (${before.timezone})")
                    }
                }
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(stringResource(R.string.calendar_action_after))
                    if (action.resultEvent != null) {
                        Text(action.resultEvent.summary)
                        Text(
                            "${action.resultEvent.startAt} – ${action.resultEvent.endAt} " +
                                "(${action.resultEvent.timezone})",
                        )
                    } else if (action.operation == GoogleCalendarActionOperation.CANCEL) {
                        Text(stringResource(R.string.calendar_action_cancelled_effect))
                    } else {
                        Text(action.proposedSummary.orEmpty())
                        Text(
                            "${action.proposedStartAt} – ${action.proposedEndAt} " +
                                "(${action.proposedTimezone})",
                        )
                    }

                }
                Text(stringResource(R.string.calendar_action_conflicts))
                if (action.conflicts.isEmpty()) {
                    Text(stringResource(R.string.calendar_action_no_conflicts))
                } else {
                    action.conflicts.forEach { event ->
                        Text("${event.summary} · ${event.startAt} – ${event.endAt}")
                    }
                }
            }
        },
        confirmButton = {
            if (unresolved) {
                TextButton(enabled = !saving, onClick = onConfirm) {
                    Text(
                        stringResource(
                            when {
                                saving -> R.string.calendar_action_saving
                                action.status == GoogleCalendarActionStatus.OUTCOME_UNKNOWN ->
                                R.string.calendar_action_retry
                                else -> R.string.calendar_action_confirm
                            },
                        ),
                    )
                }
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_cancel)) }
        },
    )
}

private fun GoogleCalendarAction.messageResource(): Int? = when (status) {
    GoogleCalendarActionStatus.PENDING -> null
    GoogleCalendarActionStatus.SUCCEEDED -> when (operation) {
        GoogleCalendarActionOperation.CREATE -> R.string.calendar_action_created
        GoogleCalendarActionOperation.RESCHEDULE -> R.string.calendar_action_rescheduled
        GoogleCalendarActionOperation.CANCEL -> R.string.calendar_action_cancelled
    }
    GoogleCalendarActionStatus.CANCELLED -> R.string.calendar_action_cancelled
    GoogleCalendarActionStatus.EXPIRED -> R.string.calendar_action_expired
    GoogleCalendarActionStatus.FAILED -> R.string.calendar_action_failed
    GoogleCalendarActionStatus.STALE -> R.string.calendar_action_stale
    GoogleCalendarActionStatus.OUTCOME_UNKNOWN -> R.string.calendar_action_outcome_unknown
}
