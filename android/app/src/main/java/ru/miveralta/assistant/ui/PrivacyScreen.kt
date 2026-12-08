package ru.miveralta.assistant.ui

import android.text.format.Formatter
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import java.util.UUID
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.PrivacyError
import ru.miveralta.assistant.PrivacyUiState
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.PartnerDataProvider
import ru.miveralta.assistant.api.model.PrivacyOperation
import ru.miveralta.assistant.api.model.PrivacyRequestView
import ru.miveralta.assistant.api.model.PrivacyRequestStatus

@Composable
internal fun PrivacyScreen(
    owner: UUID,
    displayName: String,
    familyName: String,
    viewModel: AppViewModel,
    modifier: Modifier = Modifier,
) {
    val state by viewModel.privacy.collectAsState()
    var pendingDownloadId by rememberSaveable { mutableStateOf<String?>(null) }
    val createDocument = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("application/zip"),
    ) { uri ->
        val requestId = pendingDownloadId?.let {
            runCatching { UUID.fromString(it) }.getOrNull()
        }
        if (uri != null && requestId != null) {
            viewModel.downloadPrivacyExport(owner, requestId, uri)
        }
        pendingDownloadId = null
    }

    LaunchedEffect(owner) { viewModel.refreshPrivacy(owner) }
    PrivacyScreenContent(
        displayName = displayName,
        familyName = familyName,
        state = state,
        modifier = modifier,
        onRefresh = { viewModel.refreshPrivacy(owner) },
        onRequestExport = { viewModel.requestPrivacyExport(owner) },
        onRefreshExport = { viewModel.refreshPrivacyExport(owner) },
        onDownload = { requestId ->
            pendingDownloadId = requestId.toString()
            createDocument.launch("miveralta-export-$requestId.zip")
        },
        onRequestDeletion = { viewModel.requestPrivacyDeletion(owner) },
        onConfirmDeletion = { viewModel.confirmPrivacyDeletion(owner) },
        onRetrySaveDeletionReceipt = { viewModel.retrySavePrivacyDeletionReceipt(owner) },
        onFinishDeletion = { viewModel.acknowledgePrivacyDeletion() },
    )
}

@Composable
internal fun PrivacyScreenContent(
    displayName: String,
    familyName: String,
    state: PrivacyUiState,
    onRefresh: () -> Unit,
    onRequestExport: () -> Unit,
    onRefreshExport: () -> Unit,
    onDownload: (UUID) -> Unit,
    onRequestDeletion: () -> Unit,
    onConfirmDeletion: () -> Unit,
    onRetrySaveDeletionReceipt: () -> Unit,
    onFinishDeletion: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    var showDeleteWarning by rememberSaveable { mutableStateOf(false) }

    LazyColumn(
        modifier = modifier.fillMaxSize().testTag("privacy-screen-list"),
        contentPadding = PaddingValues(vertical = 16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(displayName)
                    Text(familyName)
                }
            }
        }
        if (state.deletionConfirmed == null) item {
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(stringResource(R.string.privacy_usage_title))
                    val usage = state.usage
                    if (usage == null && state.loading) {
                        CircularProgressIndicator()
                    } else if (usage != null) {
                        Text(
                            stringResource(
                                R.string.privacy_user_usage,
                                Formatter.formatShortFileSize(context, usage.userBytes),
                                Formatter.formatShortFileSize(context, usage.userBudgetBytes),
                            ),
                        )
                        Text(
                            stringResource(
                                R.string.privacy_family_usage,
                                Formatter.formatShortFileSize(context, usage.familyBytes),
                                Formatter.formatShortFileSize(context, usage.familyBudgetBytes),
                            ),
                        )
                    }
                    OutlinedButton(onClick = onRefresh, enabled = !state.busy && !state.loading) {
                        Text(stringResource(R.string.action_retry_now))
                    }
                }
            }
        }
        if (state.deletionConfirmed == null) item {
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(stringResource(R.string.privacy_export_title))
                    Text(stringResource(R.string.privacy_export_body))
                    when (state.exportRequest?.status) {
                        PrivacyRequestStatus.PENDING,
                        PrivacyRequestStatus.PROCESSING,
                        -> {
                            Text(stringResource(state.exportRequest.status.label()))
                            OutlinedButton(
                                onClick = onRefreshExport,
                                enabled = !state.busy && !state.loading,
                            ) {
                                Text(stringResource(R.string.privacy_check_status))
                            }
                        }
                        PrivacyRequestStatus.COMPLETED -> {
                            Text(stringResource(R.string.privacy_export_ready))
                            Button(
                                onClick = { state.exportRequest.id.let(onDownload) },
                                enabled = !state.busy,
                            ) {
                                Text(
                                    stringResource(
                                        if (state.exportDownloading) R.string.privacy_export_downloading
                                        else R.string.privacy_export_download,
                                    ),
                                )
                            }
                            if (state.exportSaved) {
                                Text(stringResource(R.string.privacy_export_saved))
                            }
                        }
                        PrivacyRequestStatus.FAILED,
                        PrivacyRequestStatus.EXPIRED,
                        -> {
                            Text(stringResource(state.exportRequest.status.label()))
                            Button(
                                onClick = onRequestExport,
                                enabled = !state.busy && !state.loading,
                            ) {
                                Text(stringResource(R.string.privacy_request_export))
                            }
                        }
                        else -> if (state.exportRequestId != null) {
                            OutlinedButton(
                                onClick = onRefreshExport,
                                enabled = !state.busy && !state.loading,
                            ) {
                                Text(stringResource(R.string.privacy_check_status))
                            }
                        } else {
                            Button(
                                onClick = onRequestExport,
                                enabled = !state.busy && !state.loading && state.usage != null,
                            ) {
                                Text(stringResource(R.string.privacy_request_export))
                            }
                        }
                    }
                }
            }
        }
        item {
            Card(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(stringResource(R.string.privacy_delete_title))
                    Text(stringResource(R.string.privacy_delete_body))
                    when {
                        state.deletionConfirmed != null -> {
                            Text(stringResource(R.string.privacy_delete_queued))
                            PrivacyPartnerDataSummary(state.deletionConfirmed)
                            if (state.error == PrivacyError.DELETION_RECEIPT_SAVE) {
                                OutlinedButton(
                                    onClick = onRetrySaveDeletionReceipt,
                                    enabled = !state.busy,
                                ) {
                                    Text(stringResource(R.string.privacy_retry_save_receipt))
                                }
                            } else {
                                Button(onClick = onFinishDeletion, enabled = !state.busy) {
                                    Text(stringResource(R.string.privacy_finish_deletion))
                                }
                            }
                        }
                        state.deletionRequest?.status == PrivacyRequestStatus.AWAITING_CONFIRMATION -> {
                            Text(stringResource(R.string.privacy_delete_final_warning))
                            Button(
                                onClick = onConfirmDeletion,
                                enabled = !state.busy,
                            ) {
                                Text(stringResource(R.string.privacy_confirm_deletion))
                            }
                        }
                        state.deletionRequest == null && state.deletionRequestId != null -> {
                            OutlinedButton(
                                onClick = onRefresh,
                                enabled = !state.busy && !state.loading,
                            ) {
                                Text(stringResource(R.string.privacy_check_status))
                            }
                        }
                        state.deletionRequest?.status == PrivacyRequestStatus.EXPIRED -> {
                            Text(stringResource(R.string.privacy_status_expired))
                            OutlinedButton(
                                onClick = { showDeleteWarning = true },
                                enabled = !state.busy && !state.loading,
                            ) {
                                Text(stringResource(R.string.privacy_request_deletion))
                            }
                        }
                        state.deletionRequest?.status == PrivacyRequestStatus.FAILED -> {
                            Text(stringResource(R.string.privacy_status_failed))
                            OutlinedButton(
                                onClick = { showDeleteWarning = true },
                                enabled = !state.busy && !state.loading,
                            ) {
                                Text(stringResource(R.string.privacy_retry_deletion))
                            }
                        }
                        state.deletionRequest != null -> {
                            Text(stringResource(state.deletionRequest.status.label()))
                        }
                        else -> OutlinedButton(
                            onClick = { showDeleteWarning = true },
                            enabled = !state.busy && !state.loading && state.usage != null,
                        ) {
                            Text(stringResource(R.string.privacy_request_deletion))
                        }
                    }
                }
            }
        }
        if (state.error != null) {
            item {
                Text(
                    stringResource(state.error.label()),
                    Modifier.padding(horizontal = 16.dp),
                )
            }
        }
    }

    if (showDeleteWarning) {
        AlertDialog(
            onDismissRequest = { showDeleteWarning = false },
            title = { Text(stringResource(R.string.privacy_delete_warning_title)) },
            text = { Text(stringResource(R.string.privacy_delete_warning_body)) },
            confirmButton = {
                TextButton(
                    enabled = !state.busy,
                    onClick = {
                        showDeleteWarning = false
                        onRequestDeletion()
                    },
                ) {
                    Text(stringResource(R.string.privacy_delete_review))
                }
            },
            dismissButton = {
                TextButton(onClick = { showDeleteWarning = false }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
}

@Composable
internal fun PrivacyDeletionCompletionScreen(
    report: PrivacyRequestView,
    error: PrivacyError?,
    onDone: () -> Unit,
) {
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text(stringResource(R.string.privacy_delete_title))
        Text(stringResource(R.string.privacy_delete_queued))
        PrivacyPartnerDataSummary(report)
        if (error != null) Text(stringResource(error.label()))
        Button(onClick = onDone) {
            Text(stringResource(R.string.privacy_finish_deletion))
        }
    }
}

@Composable
private fun PrivacyPartnerDataSummary(report: PrivacyRequestView) {
    if (report.partnerDataRemaining.isEmpty()) {
        Text(stringResource(R.string.privacy_no_partner_data))
    } else {
        Text(stringResource(R.string.privacy_partner_data_heading))
        report.partnerDataRemaining.forEach { provider ->
            Text(stringResource(provider.label()))
        }
    }
}

private fun PrivacyRequestStatus.label() = when (this) {
    PrivacyRequestStatus.AWAITING_CONFIRMATION -> R.string.privacy_status_awaiting_confirmation
    PrivacyRequestStatus.PENDING -> R.string.privacy_status_pending
    PrivacyRequestStatus.PROCESSING -> R.string.privacy_status_processing
    PrivacyRequestStatus.COMPLETED -> R.string.privacy_status_completed
    PrivacyRequestStatus.EXPIRED -> R.string.privacy_status_expired
    PrivacyRequestStatus.FAILED -> R.string.privacy_status_failed
}

private fun PartnerDataProvider.label() = when (this) {
    PartnerDataProvider.KITCHEN -> R.string.privacy_partner_kitchen
    PartnerDataProvider.MOVIES -> R.string.privacy_partner_movies
    PartnerDataProvider.GOOGLE_CALENDAR -> R.string.privacy_partner_google_calendar
}

private fun PrivacyError.label() = when (this) {
    PrivacyError.NETWORK -> R.string.error_network
    PrivacyError.RATE_LIMITED -> R.string.error_rate_limited
    PrivacyError.SESSION_REQUIRED -> R.string.privacy_error_session
    PrivacyError.SERVER -> R.string.error_server
    PrivacyError.LOCAL_STORAGE -> R.string.privacy_error_local_storage
    PrivacyError.DELETION_RECEIPT_SAVE -> R.string.privacy_error_local_storage
    PrivacyError.EXPORT_DOWNLOAD -> R.string.privacy_export_error
}
