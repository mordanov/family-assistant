package ru.miveralta.assistant.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ExitToApp
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import ru.miveralta.assistant.AppViewModel
import ru.miveralta.assistant.R
import ru.miveralta.assistant.api.model.Me

internal enum class HomeDestination {
    CHAT,
    HISTORY,
    INBOX,
    SEARCH,
    IDEAS,
    TRIPS,
    TASKS,
    SHOPPING,
    RECIPES,
    MOVIES,
    GOOGLE_INTEGRATION,
    CALENDAR,
    NOTIFICATIONS,
    PROFILE,
    SETTINGS,
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun HomeScreen(
    me: Me,
    viewModel: AppViewModel,
    onLogout: () -> Unit,
    onRequestNotificationPermission: () -> Unit,
) {
    val drawer = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    val incomingShare by viewModel.incomingShare.collectAsState()
    val notificationEvent by viewModel.notificationOpenEvent.collectAsState()
    val googleCallbackEvent by viewModel.googleOAuthNavigationEvent.collectAsState()
    val privacyState by viewModel.privacy.collectAsState()
    var destination by remember { mutableStateOf(HomeDestination.CHAT) }
    var confirmLogout by remember { mutableStateOf(false) }

    if (privacyState.deletionConfirmed != null) {
        PrivacyScreen(
            me.device.id,
            me.user.displayName,
            me.family.name,
            viewModel,
        )
        return
    }

    LaunchedEffect(incomingShare?.owner) {
        if (incomingShare?.owner == me.device.id) destination = HomeDestination.CHAT
    }
    LaunchedEffect(notificationEvent?.sequence) {
        if (notificationEvent != null) destination = HomeDestination.NOTIFICATIONS
    }
    LaunchedEffect(googleCallbackEvent.sequence) {
        if (googleCallbackEvent.owner == me.device.id && googleCallbackEvent.sequence > 0) {
            destination = HomeDestination.GOOGLE_INTEGRATION
        }
    }

    ModalNavigationDrawer(
        drawerState = drawer,
        drawerContent = {
            HomeDrawer(
                selected = destination,
                displayName = me.user.displayName,
                familyName = me.family.name,
                onSelect = { next ->
                    destination = next
                    scope.launch { drawer.close() }
                },
                onSignOut = {
                    scope.launch { drawer.close() }
                    confirmLogout = true
                },
            )
        },
    ) {
        Scaffold(
            topBar = {
                TopAppBar(
                    title = { Text(stringResource(destination.label())) },
                    navigationIcon = {
                        IconButton(onClick = { scope.launch { drawer.open() } }) {
                            Icon(Icons.Filled.Menu, contentDescription = stringResource(R.string.action_open_menu))
                        }
                    },
                )
            },
        ) { padding ->
            when (destination) {
                HomeDestination.CHAT -> ChatScreen(me.device.id, viewModel, Modifier.padding(padding))
                HomeDestination.HISTORY ->
                    CaptureScreen(me.device.id, viewModel, history = true, Modifier.padding(padding))
                HomeDestination.INBOX -> InboxScreen(me.device.id, viewModel, Modifier.padding(padding))
                HomeDestination.SEARCH -> SearchScreen(me.device.id, viewModel, Modifier.padding(padding))
                HomeDestination.IDEAS -> IdeasScreen(me.device.id, viewModel, Modifier.padding(padding))
                HomeDestination.TRIPS -> TripsScreen(me.device.id, viewModel, Modifier.padding(padding))
                HomeDestination.TASKS ->
                    TasksScreen(me.device.id, me.user.id, viewModel, Modifier.padding(padding))
                HomeDestination.SHOPPING -> ShoppingScreen(me.device.id, viewModel, Modifier.padding(padding))
                HomeDestination.RECIPES -> RecipeStatusCard(
                    me.device.id,
                    viewModel,
                    Modifier.padding(padding),
                    onReviewInInbox = { destination = HomeDestination.INBOX },
                )
                HomeDestination.MOVIES -> MoviesScreen(
                    me.device.id,
                    viewModel,
                    Modifier.padding(padding),
                )
                HomeDestination.GOOGLE_INTEGRATION -> GoogleIntegrationScreen(
                    me.device.id,
                    viewModel,
                    Modifier.padding(padding),
                )
                HomeDestination.CALENDAR -> CalendarScreen(
                    me.device.id,
                    viewModel,
                    Modifier.padding(padding),
                )
                HomeDestination.NOTIFICATIONS -> NotificationsScreen(
                    me.device.id,
                    viewModel,
                    Modifier.padding(padding),
                    onRequestNotificationPermission,
                )
                HomeDestination.PROFILE -> PrivacyScreen(
                    me.device.id,
                    me.user.displayName,
                    me.family.name,
                    viewModel,
                    Modifier.padding(padding),
                )
                else -> UnavailableScreen(destination, Modifier.padding(padding))
            }
        }
    }

    if (confirmLogout) {
        AlertDialog(
            onDismissRequest = { confirmLogout = false },
            title = { Text(stringResource(R.string.sign_out_title)) },
            text = { Text(stringResource(R.string.sign_out_body)) },
            confirmButton = {
                TextButton(onClick = {
                    confirmLogout = false
                    onLogout()
                }) { Text(stringResource(R.string.action_sign_out)) }
            },
            dismissButton = {
                TextButton(onClick = { confirmLogout = false }) {
                    Text(stringResource(R.string.action_cancel))
                }
            },
        )
    }
}

@Composable
internal fun HomeDrawer(
    selected: HomeDestination,
    displayName: String,
    familyName: String,
    onSelect: (HomeDestination) -> Unit,
    onSignOut: () -> Unit,
) {
    ModalDrawerSheet {
        Column(
            Modifier.fillMaxHeight()
                .verticalScroll(rememberScrollState())
                .padding(bottom = 16.dp),
        ) {
            Column(Modifier.padding(16.dp)) {
                Text(displayName, style = MaterialTheme.typography.titleMedium)
                Text(familyName, style = MaterialTheme.typography.bodyMedium)
            }
            HorizontalDivider()
            HomeDestination.entries.forEach { destination ->
                NavigationDrawerItem(
                    label = { Text(stringResource(destination.label())) },
                    selected = selected == destination,
                    onClick = { onSelect(destination) },
                    modifier = Modifier.padding(horizontal = 12.dp),
                )
            }
            NavigationDrawerItem(
                label = { Text(stringResource(R.string.action_sign_out)) },
                icon = { Icon(Icons.AutoMirrored.Filled.ExitToApp, contentDescription = null) },
                selected = false,
                onClick = onSignOut,
                modifier = Modifier.padding(horizontal = 12.dp),
            )
        }
    }
}

@Composable
private fun UnavailableScreen(destination: HomeDestination, modifier: Modifier) {
    Column(modifier.padding(16.dp)) {
        Text(stringResource(destination.label()), style = MaterialTheme.typography.titleLarge)
        Text(stringResource(R.string.destination_unavailable))
    }
}

internal fun HomeDestination.label() = when (this) {
    HomeDestination.CHAT -> R.string.chat_title
    HomeDestination.HISTORY -> R.string.capture_history
    HomeDestination.INBOX -> R.string.destination_inbox
    HomeDestination.SEARCH -> R.string.destination_search
    HomeDestination.IDEAS -> R.string.destination_ideas
    HomeDestination.TRIPS -> R.string.destination_trips
    HomeDestination.TASKS -> R.string.destination_tasks
    HomeDestination.SHOPPING -> R.string.destination_shopping
    HomeDestination.RECIPES -> R.string.destination_recipes
    HomeDestination.MOVIES -> R.string.destination_movies
    HomeDestination.GOOGLE_INTEGRATION -> R.string.destination_google_calendar
    HomeDestination.CALENDAR -> R.string.destination_calendar
    HomeDestination.NOTIFICATIONS -> R.string.destination_notifications
    HomeDestination.PROFILE -> R.string.destination_profile
    HomeDestination.SETTINGS -> R.string.destination_settings
}
