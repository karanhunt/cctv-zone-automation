package com.karanhunt.zonecontrol.ui

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ExitToApp
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.karanhunt.zonecontrol.ZoneControlApp
import com.karanhunt.zonecontrol.data.AppContainer
import com.karanhunt.zonecontrol.ui.theme.ZoneTheme
import io.github.jan.supabase.auth.status.SessionStatus

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val container = (application as ZoneControlApp).container
        setContent {
            ZoneTheme {
                Surface(Modifier.fillMaxSize()) {
                    if (!container.isConfigured) {
                        MessageState(
                            "App not configured",
                            "Add supabase.url and supabase.anonKey to android/local.properties and rebuild.",
                        )
                    } else {
                        Root(container)
                    }
                }
            }
        }
    }
}

@Composable
private fun Root(container: AppContainer) {
    val authVm: AuthViewModel = viewModel { AuthViewModel(container.auth) }
    val status by authVm.status.collectAsStateWithLifecycle()
    when (status) {
        is SessionStatus.Authenticated -> {
            // Keyed by user so a different login never sees the previous user's data.
            val userId = authVm.userId ?: "user"
            val roomVm: RoomViewModel = viewModel(key = "room-$userId") {
                RoomViewModel(container.rooms, container.online)
            }
            MainScaffold(container, authVm, roomVm, userId)
        }
        is SessionStatus.Initializing -> LoadingState("Starting…")
        else -> LoginScreen(authVm)  // NotAuthenticated, or the saved session could not be refreshed
    }
}

private enum class Tab(val label: String, val icon: ImageVector) {
    DASHBOARD("Dashboard", Icons.Filled.Home),
    APPLIANCES("Appliances", Icons.Filled.Build),
    SETTINGS("Settings", Icons.Filled.Settings),
    HISTORY("History", Icons.AutoMirrored.Filled.List),
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun MainScaffold(container: AppContainer, authVm: AuthViewModel, roomVm: RoomViewModel, userId: String) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val state by roomVm.state.collectAsStateWithLifecycle()
    val snackbar = remember { SnackbarHostState() }

    LaunchedEffect(state.message) {
        state.message?.let {
            snackbar.showSnackbar(it)
            roomVm.consumeMessage()
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text(state.room?.name ?: "Zone Control") },
                actions = {
                    IconButton(onClick = { authVm.signOut() }) {
                        Icon(Icons.AutoMirrored.Filled.ExitToApp, contentDescription = "Log out")
                    }
                },
            )
        },
        bottomBar = {
            NavigationBar {
                Tab.entries.forEachIndexed { i, t ->
                    NavigationBarItem(
                        selected = tab == i,
                        onClick = { tab = i },
                        icon = { Icon(t.icon, contentDescription = null) },
                        label = { Text(t.label) },
                    )
                }
            }
        },
        snackbarHost = { SnackbarHost(snackbar) },
    ) { padding ->
        Column(Modifier.padding(padding).fillMaxSize()) {
            if (!state.online) OfflineBanner()
            when {
                state.loading -> LoadingState()
                state.noRoom -> MessageState(
                    "No room yet",
                    "Your account (${authVm.userEmail ?: "?"}) isn't a member of any room. Ask the installer to add you.",
                    "Try again", roomVm::refresh,
                )
                state.room == null -> MessageState(
                    if (state.online) "Couldn't load the room" else "No connection",
                    state.error ?: "Connect to the internet to load the room.",
                    "Retry", roomVm::refresh,
                )
                else -> when (Tab.entries[tab]) {
                    Tab.DASHBOARD -> DashboardScreen(state, roomVm::setAutomation, roomVm::requestSnapshot, roomVm::closeSnapshot)
                    Tab.APPLIANCES -> AppliancesScreen(state, roomVm::setRemote) { ch -> roomVm.setOverride(ch, null) }
                    Tab.SETTINGS -> SettingsScreen(state, roomVm::saveSettings)
                    Tab.HISTORY -> {
                        val roomId = state.room!!.id
                        val historyVm: HistoryViewModel = viewModel(key = "history-$userId-$roomId") {
                            HistoryViewModel(container.rooms, roomId)
                        }
                        HistoryScreen(historyVm, state.online)
                    }
                }
            }
        }
    }
}
