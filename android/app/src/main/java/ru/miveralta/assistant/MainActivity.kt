package ru.miveralta.assistant

import android.content.Intent
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.remember
import ru.miveralta.assistant.ui.EnrollmentScreen
import ru.miveralta.assistant.ui.HomeScreen

class MainActivity : ComponentActivity() {
    private val viewModel: AppViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) receive(intent)
        setContent {
            MaterialTheme {
                Surface {
                    val session by viewModel.session.collectAsState()
                    val current = session
                    if (current == null) {
                        val controller = remember { viewModel.enrollment() }
                        EnrollmentScreen(controller)
                    } else {
                        key(current.me.device.id) {
                            HomeScreen(me = current.me, viewModel = viewModel, onLogout = viewModel::logout)
                        }
                    }

                    override fun onNewIntent(intent: Intent) {
                        super.onNewIntent(intent)
                        receive(intent)
                    }

                    private fun receive(intent: Intent) {
                        if (intent.action in setOf(Intent.ACTION_SEND, Intent.ACTION_SEND_MULTIPLE) && !viewModel.receiveShare(intent)) {
                            Toast.makeText(this, R.string.capture_sign_in_to_share, Toast.LENGTH_LONG).show()
                        }
                    }
                }
            }
        }
    }
}
