package ru.miveralta.assistant.probe

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp

@Composable
fun ProbeScreen(viewModel: ProbeViewModel) {
    val state by viewModel.state.collectAsState()
    Column(
        modifier = Modifier.fillMaxSize().padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("Connection check", style = MaterialTheme.typography.headlineSmall)
        Text(
            "Staging test only. Sends one probe to the server and shows the stored receipt.",
            style = MaterialTheme.typography.bodyMedium,
        )
        OutlinedTextField(
            value = state.baseUrl,
            onValueChange = viewModel::onBaseUrlChange,
            label = { Text("Server address") },
            singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
            modifier = Modifier.fillMaxWidth(),
        )
        OutlinedTextField(
            value = state.token,
            onValueChange = viewModel::onTokenChange,
            label = { Text("Probe credential") },
            singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
            modifier = Modifier.fillMaxWidth(),
        )
        Text("Probe ID: ${state.probeId}", style = MaterialTheme.typography.bodySmall)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = viewModel::send, enabled = !state.sending && state.token.isNotBlank()) {
                Text(if (state.result is ProbeResult.Failure) "Retry" else "Send probe")
            }
            OutlinedButton(onClick = viewModel::regenerateProbeId, enabled = !state.sending) {
                Text("New probe ID")
            }
        }
        if (state.sending) CircularProgressIndicator()
        Column(Modifier.semantics { liveRegion = LiveRegionMode.Polite }) {
            when (val result = state.result) {
                is ProbeResult.Success -> Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(16.dp)) {
                        Text("Stored", style = MaterialTheme.typography.titleMedium)
                        Text("Probe: ${result.receipt.probeId}")
                        Text("Persisted at: ${result.receipt.persistedAt}")
                    }
                }
                is ProbeResult.Failure -> Text(result.message, color = MaterialTheme.colorScheme.error)
                null -> Unit
            }
        }
    }
}
