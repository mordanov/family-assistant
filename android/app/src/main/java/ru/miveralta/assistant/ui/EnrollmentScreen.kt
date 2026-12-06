package ru.miveralta.assistant.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import ru.miveralta.assistant.R
import ru.miveralta.assistant.enrollment.EnrollmentController
import ru.miveralta.assistant.enrollment.EnrollmentState
import ru.miveralta.assistant.enrollment.Outcome
import ru.miveralta.assistant.enrollment.SubmitError

@Composable
fun EnrollmentScreen(controller: EnrollmentController) {
    val state by controller.state.collectAsState()
    Column(
        modifier = Modifier.fillMaxSize().padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        when (val s = state) {
            is EnrollmentState.EnterName -> EnterName(s, controller)
            is EnrollmentState.Waiting -> Waiting(s, controller)
            is EnrollmentState.Finished -> Finished(s, controller)
            EnrollmentState.Approved -> CircularProgressIndicator()
        }
    }
}

@Composable
private fun EnterName(state: EnrollmentState.EnterName, controller: EnrollmentController) {
    Text(stringResource(R.string.enroll_welcome_title), style = MaterialTheme.typography.headlineMedium)
    Text(
        stringResource(R.string.enroll_welcome_body),
        style = MaterialTheme.typography.bodyLarge,
        textAlign = TextAlign.Center,
    )
    OutlinedTextField(
        value = state.name,
        onValueChange = controller::onNameChange,
        label = { Text(stringResource(R.string.enroll_name_label)) },
        singleLine = true,
        enabled = !state.submitting,
        keyboardOptions = KeyboardOptions(
            capitalization = KeyboardCapitalization.Words,
            imeAction = ImeAction.Done,
        ),
        keyboardActions = KeyboardActions(onDone = { controller.submit() }),
        modifier = Modifier.fillMaxWidth(),
    )
    state.error?.let { error ->
        Text(
            stringResource(
                when (error) {
                    SubmitError.NETWORK -> R.string.error_network
                    SubmitError.RATE_LIMITED -> R.string.error_rate_limited
                    SubmitError.SERVER -> R.string.error_server
                },
            ),
            color = MaterialTheme.colorScheme.error,
            modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
        )
    }
    Button(
        onClick = controller::submit,
        enabled = !state.submitting && state.name.isNotBlank(),
        modifier = Modifier.fillMaxWidth(),
    ) {
        if (state.submitting) {
            CircularProgressIndicator(modifier = Modifier.size(20.dp), strokeWidth = 2.dp)
        } else {
            Text(stringResource(R.string.enroll_continue))
        }
    }
}

@Composable
private fun Waiting(state: EnrollmentState.Waiting, controller: EnrollmentController) {
    Text(stringResource(R.string.enroll_code_title), style = MaterialTheme.typography.titleLarge)
    val spokenCode = state.code.replace("-", " ").toCharArray().joinToString(" ")
    Text(
        state.code,
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.Bold,
        fontSize = 34.sp,
        letterSpacing = 2.sp,
        modifier = Modifier.semantics { contentDescription = spokenCode },
    )
    Text(
        stringResource(R.string.enroll_code_instructions),
        style = MaterialTheme.typography.bodyLarge,
        textAlign = TextAlign.Center,
    )
    Text(
        stringResource(R.string.enroll_expires_at, formatTime(state.expiresAt)),
        style = MaterialTheme.typography.bodyMedium,
    )
    Column(
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(8.dp),
        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
    ) {
        if (state.offline) {
            Text(stringResource(R.string.enroll_offline), color = MaterialTheme.colorScheme.error)
            TextButton(onClick = controller::retryNow) { Text(stringResource(R.string.action_retry_now)) }
        } else {
            CircularProgressIndicator(modifier = Modifier.size(28.dp))
            Text(stringResource(R.string.enroll_waiting))
        }
    }
    OutlinedButton(onClick = controller::cancel, enabled = !state.cancelling) {
        Text(stringResource(R.string.enroll_cancel))
    }
}

@Composable
private fun Finished(state: EnrollmentState.Finished, controller: EnrollmentController) {
    val (title, body) = when (state.outcome) {
        Outcome.REJECTED -> R.string.enroll_rejected_title to R.string.enroll_rejected_body
        Outcome.EXPIRED -> R.string.enroll_expired_title to R.string.enroll_expired_body
        Outcome.CANCELLED -> R.string.enroll_cancelled_title to R.string.enroll_cancelled_body
    }
    Text(stringResource(title), style = MaterialTheme.typography.headlineSmall)
    Text(stringResource(body), style = MaterialTheme.typography.bodyLarge, textAlign = TextAlign.Center)
    Button(onClick = controller::startAgain) { Text(stringResource(R.string.enroll_start_again)) }
}

private fun formatTime(instant: Instant): String =
    DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT).withZone(ZoneId.systemDefault()).format(instant)
