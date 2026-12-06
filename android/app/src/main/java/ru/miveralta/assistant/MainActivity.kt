package ru.miveralta.assistant

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import ru.miveralta.assistant.probe.ProbeScreen
import ru.miveralta.assistant.probe.ProbeViewModel

class MainActivity : ComponentActivity() {
    private val probeViewModel: ProbeViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme {
                Surface { ProbeScreen(probeViewModel) }
            }
        }
    }
}
