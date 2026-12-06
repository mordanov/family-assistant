package ru.miveralta.assistant

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import ru.miveralta.assistant.ui.EnrollmentScreen
import ru.miveralta.assistant.ui.HomeScreen

class MainActivity : ComponentActivity() {
    private val viewModel: AppViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme {
                Surface {
                    val session by viewModel.session.collectAsState()
                    val current = session
                    if (current == null) {
                        val controller = remember { viewModel.enrollment() }
                        EnrollmentScreen(controller)
                    } else {
                        HomeScreen(me = current.me, onLogout = viewModel::logout)
                    }
                }
            }
        }
    }
}
