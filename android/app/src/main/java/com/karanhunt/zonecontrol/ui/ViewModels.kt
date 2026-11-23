package com.karanhunt.zonecontrol.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.karanhunt.zonecontrol.data.AuthRepository
import com.karanhunt.zonecontrol.data.Device
import com.karanhunt.zonecontrol.data.EventLog
import com.karanhunt.zonecontrol.data.Relay
import com.karanhunt.zonecontrol.data.Room
import com.karanhunt.zonecontrol.data.RoomChange
import com.karanhunt.zonecontrol.data.RoomRepository
import com.karanhunt.zonecontrol.data.RoomSettings
import com.karanhunt.zonecontrol.data.SensorReading
import com.karanhunt.zonecontrol.data.Zone
import com.karanhunt.zonecontrol.domain.SettingsForm
import com.karanhunt.zonecontrol.domain.Validation
import com.karanhunt.zonecontrol.domain.canRemoteControl
import com.karanhunt.zonecontrol.domain.SNAPSHOT_WAIT_S
import com.karanhunt.zonecontrol.domain.friendlyError
import com.karanhunt.zonecontrol.domain.snapshotAnswers
import com.karanhunt.zonecontrol.domain.validate
import io.github.jan.supabase.auth.status.SessionStatus
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.retryWhen
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import java.time.Duration
import java.time.Instant

private fun friendly(e: Throwable): String = friendlyError(e.message, e::class.simpleName)

// ---------------- auth (FR-A1) ----------------

class AuthViewModel(private val auth: AuthRepository) : ViewModel() {
    val status: StateFlow<SessionStatus> = auth.status
    var signingIn by mutableStateOf(false)
        private set
    var error by mutableStateOf<String?>(null)
        private set

    val userEmail: String? get() = auth.currentUserEmail()
    val userId: String? get() = auth.currentUserId()

    fun signIn(email: String, password: String) {
        if (email.isBlank() || password.isBlank()) {
            error = "Enter your email and password"
            return
        }
        viewModelScope.launch {
            signingIn = true
            error = null
            try {
                auth.signIn(email.trim(), password)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                error = friendly(e)
            } finally {
                signingIn = false
            }
        }
    }

    fun signOut() {
        viewModelScope.launch { runCatching { auth.signOut() } }
    }
}

// ---------------- room: dashboard, appliances, settings ----------------

data class RoomUiState(
    val loading: Boolean = true,
    val error: String? = null,
    val noRoom: Boolean = false,
    val room: Room? = null,
    val relays: List<Relay> = emptyList(),
    val zones: List<Zone> = emptyList(),
    val settings: RoomSettings? = null,
    val devices: List<Device> = emptyList(),
    val now: Instant = Instant.now(),
    val online: Boolean = true,
    val busy: Set<String> = emptySet(),
    val message: String? = null,
    val snapshot: SnapshotUi = SnapshotUi.Hidden,
) {
    fun device(kind: String): Device? = devices.firstOrNull { it.kind == kind }
}

/** P11: the "Show camera" window. */
sealed interface SnapshotUi {
    data object Hidden : SnapshotUi
    data object Waiting : SnapshotUi
    data class Ready(val jpeg: ByteArray, val takenAt: String?) : SnapshotUi
    data class Failed(val message: String) : SnapshotUi
}

class RoomViewModel(private val repo: RoomRepository, online: Flow<Boolean>) : ViewModel() {
    private val _state = MutableStateFlow(RoomUiState())
    val state: StateFlow<RoomUiState> = _state.asStateFlow()
    private var liveJob: Job? = null
    private var loadJob: Job? = null

    init {
        viewModelScope.launch {
            online.collect { on ->
                val wasOnline = _state.value.online
                _state.update { it.copy(online = on) }
                when {
                    on && (!wasOnline || _state.value.room == null) -> refresh()  // back online → reload
                    !on && _state.value.room == null -> _state.update { it.copy(loading = false) }
                }
            }
        }
        viewModelScope.launch {  // clock for "pending" and online/offline chips
            while (isActive) {
                delay(1_000)
                _state.update { it.copy(now = Instant.now()) }
            }
        }
        viewModelScope.launch {  // FR-A7: device status refreshed every 10 s
            while (isActive) {
                delay(10_000)
                refreshDevices()
            }
        }
    }

    fun refresh() {
        loadJob?.cancel()
        loadJob = viewModelScope.launch {
            _state.update { it.copy(loading = it.room == null, error = null) }
            try {
                val room = repo.myRoom()
                if (room == null) {
                    _state.update { it.copy(loading = false, noRoom = true) }
                    return@launch
                }
                coroutineScope {
                    val relays = async { repo.relays(room.id) }
                    val zones = async { repo.zones(room.id) }
                    val settings = async { repo.settings(room.id) }
                    val devices = async { repo.devices(room.id) }
                    _state.update {
                        it.copy(
                            loading = false, noRoom = false, room = room, relays = relays.await(),
                            zones = zones.await(), settings = settings.await(), devices = devices.await(),
                        )
                    }
                }
                startLive(room.id)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(loading = false, error = friendly(e)) }
            }
        }
    }

    private suspend fun refreshDevices() {
        val room = _state.value.room ?: return
        if (!_state.value.online) return
        runCatching { repo.devices(room.id) }.onSuccess { d -> _state.update { it.copy(devices = d) } }
    }

    private fun startLive(roomId: String) {
        liveJob?.cancel()
        liveJob = viewModelScope.launch {
            repo.changes(roomId)
                .retryWhen { _, attempt ->
                    delay(Duration.ofSeconds(minOf(30L, 1L shl attempt.toInt().coerceAtMost(5))).toMillis())
                    true
                }
                .collect { change -> apply(change) }
        }
    }

    private fun apply(change: RoomChange) = _state.update { s ->
        when (change) {
            is RoomChange.RelayChanged ->
                s.copy(relays = s.relays.map { if (it.channel == change.relay.channel) change.relay else it })
            is RoomChange.ZoneChanged ->
                s.copy(zones = s.zones.map { if (it.key == change.zone.key) change.zone else it })
            is RoomChange.SettingsChanged -> s.copy(settings = change.settings)
        }
    }

    fun setRemote(channel: Int, on: Boolean) {
        val s = _state.value
        val room = s.room ?: return
        if (!canRemoteControl(s.settings)) return
        if (s.settings?.automationEnabled == true) return setOverride(channel, on)  // K11
        val key = "relay-$channel"
        val before = s.relays.firstOrNull { it.channel == channel }?.remoteOn ?: return
        // Show the new state at once (slow hotspot networks made the buttons feel dead);
        // put it back if the server refuses.
        fun show(v: Boolean) = _state.update { st ->
            st.copy(relays = st.relays.map {
                if (it.channel == channel) it.copy(remoteOn = v, updatedAt = Instant.now().toString()) else it
            })
        }
        viewModelScope.launch {
            _state.update { it.copy(busy = it.busy + key) }
            show(on)
            try {
                repo.setRemote(room.id, channel, on)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                show(before)
                _state.update { it.copy(message = "Couldn't change relay $channel: ${friendly(e)}") }
            } finally {
                _state.update { it.copy(busy = it.busy - key) }
            }
        }
    }

    /** K11: force a relay while automation is on; null = give it back to the camera. */
    fun setOverride(channel: Int, on: Boolean?) {
        val s = _state.value
        val room = s.room ?: return
        val key = "relay-$channel"
        val before = s.relays.firstOrNull { it.channel == channel } ?: return
        fun show(v: Boolean?) = _state.update { st ->
            st.copy(relays = st.relays.map {
                if (it.channel == channel) it.copy(overrideOn = v, updatedAt = Instant.now().toString()) else it
            })
        }
        viewModelScope.launch {
            _state.update { it.copy(busy = it.busy + key) }
            show(on)
            try {
                repo.setOverride(room.id, channel, on)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                show(before.overrideOn)
                _state.update { it.copy(message = "Couldn't change relay $channel: ${friendly(e)}") }
            } finally {
                _state.update { it.copy(busy = it.busy - key) }
            }
        }
    }

    private var snapshotJob: Job? = null

    /** P11: ask the PC for a snapshot and wait for it (up to SNAPSHOT_WAIT_S). */
    fun requestSnapshot() {
        val room = _state.value.room ?: return
        snapshotJob?.cancel()
        snapshotJob = viewModelScope.launch {
            _state.update { it.copy(snapshot = SnapshotUi.Waiting) }
            try {
                val asked = Instant.now()
                repo.requestSnapshot(room.id)
                val until = asked.plusSeconds(SNAPSHOT_WAIT_S)
                while (Instant.now().isBefore(until)) {
                    delay(1_500)
                    val s = repo.snapshot(room.id)
                    if (s?.imageJpeg != null && snapshotAnswers(asked, s.takenAt)) {
                        val bytes = java.util.Base64.getDecoder().decode(s.imageJpeg)
                        _state.update { it.copy(snapshot = SnapshotUi.Ready(bytes, s.takenAt)) }
                        return@launch
                    }
                }
                _state.update {
                    it.copy(snapshot = SnapshotUi.Failed(
                        "No picture from the classroom PC. Is the vision worker running and the camera OK?"))
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(snapshot = SnapshotUi.Failed(friendly(e))) }
            }
        }
    }

    fun closeSnapshot() {
        snapshotJob?.cancel()
        _state.update { it.copy(snapshot = SnapshotUi.Hidden) }  // the picture is dropped from memory
    }

    fun setAutomation(enabled: Boolean) {
        val room = _state.value.room ?: return
        val before = _state.value.settings?.automationEnabled ?: return
        viewModelScope.launch {
            // Flip the switch at once; undo if the server refuses.
            _state.update { st -> st.copy(busy = st.busy + "automation", settings = st.settings?.copy(automationEnabled = enabled)) }
            try {
                repo.setAutomation(room.id, enabled)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { st -> st.copy(settings = st.settings?.copy(automationEnabled = before)) }
                _state.update { it.copy(message = "Couldn't change automation: ${friendly(e)}") }
            } finally {
                _state.update { it.copy(busy = it.busy - "automation") }
            }
        }
    }

    /** Returns field errors, or a general error under the key "", or empty on success. */
    suspend fun saveSettings(form: SettingsForm): Map<String, String> {
        val room = _state.value.room ?: return mapOf("" to "Room not loaded")
        return when (val v = validate(form)) {
            is Validation.Errors -> v.errors
            is Validation.Ok -> try {
                repo.saveSettings(room.id, v.value)
                repo.settings(room.id)?.let { fresh -> _state.update { it.copy(settings = fresh) } }
                emptyMap()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                mapOf("" to friendly(e))  // e.g. a DB check-constraint message
            }
        }
    }

    fun consumeMessage() = _state.update { it.copy(message = null) }
}

// ---------------- history (FR-A6) ----------------

data class HistoryState(
    val loading: Boolean = true,
    val error: String? = null,
    val events: List<EventLog> = emptyList(),
    val loadingMore: Boolean = false,
    val endReached: Boolean = false,
    val sensors: List<SensorReading> = emptyList(),
)

class HistoryViewModel(private val repo: RoomRepository, private val roomId: String) : ViewModel() {
    private val _state = MutableStateFlow(HistoryState())
    val state: StateFlow<HistoryState> = _state.asStateFlow()

    // No init load: HistoryScreen calls reload() every time the tab is opened, so new
    // events show up (the ViewModel outlives tab switches). The full-screen spinner is
    // only for the first load; later refreshes keep the current list on screen.
    fun reload() {
        viewModelScope.launch {
            _state.update { it.copy(loading = it.events.isEmpty(), error = null) }
            try {
                coroutineScope {
                    val events = async { repo.events(roomId, 0, PAGE) }
                    val sensors = async { repo.sensorHistory(roomId, Instant.now().minus(Duration.ofHours(24))) }
                    val e = events.await()
                    _state.update {
                        it.copy(loading = false, events = e, endReached = e.size < PAGE, sensors = sensors.await())
                    }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(loading = false, error = friendly(e)) }
            }
        }
    }

    fun loadMore() {
        val s = _state.value
        if (s.loadingMore || s.endReached || s.loading) return
        viewModelScope.launch {
            _state.update { it.copy(loadingMore = true) }
            try {
                val more = repo.events(roomId, s.events.size.toLong(), PAGE)
                _state.update { it.copy(events = it.events + more, endReached = more.size < PAGE, loadingMore = false) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.update { it.copy(loadingMore = false, error = friendly(e)) }
            }
        }
    }

    companion object {
        const val PAGE = 50L
    }
}
