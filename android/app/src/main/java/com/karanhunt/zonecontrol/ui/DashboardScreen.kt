package com.karanhunt.zonecontrol.ui

import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.TextButton
import androidx.compose.runtime.remember
import androidx.compose.ui.graphics.asImageBitmap
import com.karanhunt.zonecontrol.domain.parseInstant
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.karanhunt.zonecontrol.data.Zone
import com.karanhunt.zonecontrol.domain.CameraStatus
import com.karanhunt.zonecontrol.domain.cameraStatus
import com.karanhunt.zonecontrol.domain.formatTime
import com.karanhunt.zonecontrol.domain.isOnline
import com.karanhunt.zonecontrol.domain.sensorsFrom
import com.karanhunt.zonecontrol.ui.theme.StatusColors
import java.util.Locale

/** FR-A2: device status, automation switch, 2×2 zone grid, latest sensors. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun DashboardScreen(
    state: RoomUiState,
    onAutomation: (Boolean) -> Unit,
    onShowCamera: () -> Unit = {},
    onCloseCamera: () -> Unit = {},
) {
    val esp = state.device("esp32")
    val vision = state.device("vision")
    val espOnline = isOnline(esp?.lastSeenAt, state.now)
    val camera = cameraStatus(vision, state.now)

    Column(
        Modifier.verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        // Summary at a glance
        Card(
            Modifier.fillMaxWidth(),
            colors = CardDefaults.cardColors(
                containerColor = MaterialTheme.colorScheme.primaryContainer,
                contentColor = MaterialTheme.colorScheme.onPrimaryContainer,
            ),
        ) {
            Row(Modifier.padding(16.dp).fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                SummaryNumber(state.zones.sumOf { it.personCount }.toString(), "people now")
                SummaryNumber("${state.zones.count { it.occupied }}/${state.zones.size}", "zones occupied")
                SummaryNumber("${state.relays.count { it.actualOn }}/${state.relays.size}", "appliances ON")
            }
        }

        // Device status (online = seen within 15 s)
        Card(Modifier.fillMaxWidth()) {
            FlowRow(
                Modifier.padding(16.dp),
                horizontalArrangement = Arrangement.spacedBy(20.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                StatusDot(
                    if (espOnline) "ESP32 online" else "ESP32 offline",
                    if (espOnline) StatusColors.ok else StatusColors.bad,
                )
                when (camera) {
                    CameraStatus.OK -> StatusDot("Camera OK", StatusColors.ok)
                    CameraStatus.CAMERA_OFFLINE -> StatusDot("Camera offline", StatusColors.bad)
                    CameraStatus.CAMERA_MOVED -> StatusDot("Camera moved", StatusColors.bad)
                    CameraStatus.WORKER_OFFLINE -> StatusDot("Vision worker offline", StatusColors.bad)
                }
            }
        }

        // Automation switch
        val settings = state.settings
        Card(Modifier.fillMaxWidth()) {
            Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Automation", style = MaterialTheme.typography.titleMedium)
                    Text(
                        if (settings?.automationEnabled == true) "Camera + sensors control the appliances"
                        else "Appliances follow the app (remote control)",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
                Switch(
                    checked = settings?.automationEnabled == true,
                    onCheckedChange = onAutomation,
                    enabled = settings != null && "automation" !in state.busy && state.online,
                )
            }
        }

        // P11: camera snapshot on request
        Card(Modifier.fillMaxWidth()) {
            Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Camera check", style = MaterialTheme.typography.titleMedium)
                    Text(
                        "One picture from the classroom PC with the zones drawn. Deleted after 10 minutes.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
                Button(
                    onClick = onShowCamera,
                    enabled = camera == CameraStatus.OK && state.online && state.snapshot !is SnapshotUi.Waiting,
                ) { Text("Show camera") }
            }
        }
        SnapshotDialog(state.snapshot, onCloseCamera)

        // Zones
        Text("Zones", style = MaterialTheme.typography.titleMedium)
        if (state.zones.isEmpty()) {
            Text("No zones configured for this room.", style = MaterialTheme.typography.bodyMedium)
        } else {
            val byKey = state.zones.associateBy { it.key }
            for (row in listOf(listOf("A", "B"), listOf("C", "D"))) {
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    row.forEach { key -> ZoneTile(key, byKey[key], camera != CameraStatus.OK, Modifier.weight(1f)) }
                }
            }
            if (camera != CameraStatus.OK) {
                Text(
                    if (camera == CameraStatus.CAMERA_MOVED)
                        "Camera moved — re-mark the zones in the PC app. Appliances keep their last state."
                    else "Camera data unavailable — zones show the last known state.",
                    style = MaterialTheme.typography.bodySmall, color = StatusColors.warn,
                )
            }
        }

        // Sensors (from the ESP32's latest report)
        val s = sensorsFrom(esp)
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Sensors", style = MaterialTheme.typography.titleMedium)
                SensorRow("Temperature", s.temperatureC?.let { String.format(Locale.ENGLISH, "%.1f °C", it) })
                SensorRow("CO₂", s.co2Ppm?.let { "${it.toInt()} ppm" })
                SensorRow("Light (LDR)", s.ldr?.let { "${it.toInt()} / 4095" })
                Text(
                    if (esp == null) "No ESP32 report yet"
                    else "Reported ${formatTime(s.reportedAt)}" + if (!espOnline) " (ESP32 offline)" else "",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }
    }
}

@Composable
private fun ZoneTile(key: String, zone: Zone?, stale: Boolean, modifier: Modifier) {
    val occupied = zone?.occupied == true
    Card(
        modifier.aspectRatio(1.4f),
        colors = CardDefaults.cardColors(
            containerColor = if (occupied) StatusColors.on else MaterialTheme.colorScheme.surfaceVariant,
            contentColor = if (occupied) Color.Black else MaterialTheme.colorScheme.onSurfaceVariant,
        ),
    ) {
        Column(Modifier.padding(12.dp).fillMaxWidth()) {
            Text("Zone $key", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(4.dp))
            Text(if (zone == null) "—" else if (occupied) "Occupied" else "Empty")
            Text(
                when (val n = zone?.personCount) {
                    null -> ""
                    1 -> "1 person"
                    else -> "$n people"
                } + if (stale) " (last known)" else "",
                style = MaterialTheme.typography.bodySmall,
            )
        }
    }
}

@Composable
private fun SummaryNumber(value: String, label: String) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(value, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text(label, style = MaterialTheme.typography.labelMedium)
    }
}

@Composable
private fun SnapshotDialog(snap: SnapshotUi, onClose: () -> Unit) {
    if (snap is SnapshotUi.Hidden) return
    AlertDialog(
        onDismissRequest = onClose,
        confirmButton = { TextButton(onClick = onClose) { Text("Close") } },
        title = { Text("Camera") },
        text = {
            when (snap) {
                is SnapshotUi.Waiting -> Row(verticalAlignment = Alignment.CenterVertically) {
                    CircularProgressIndicator(Modifier.size(24.dp))
                    Spacer(Modifier.width(12.dp))
                    Text("Asking the classroom PC for a picture…")
                }
                is SnapshotUi.Failed -> Text(snap.message, color = StatusColors.bad)
                is SnapshotUi.Ready -> {
                    val bitmap = remember(snap) { BitmapFactory.decodeByteArray(snap.jpeg, 0, snap.jpeg.size) }
                    Column {
                        if (bitmap != null) {
                            Image(bitmap.asImageBitmap(), contentDescription = "Classroom camera snapshot",
                                modifier = Modifier.fillMaxWidth())
                        } else {
                            Text("The picture could not be shown.", color = StatusColors.bad)
                        }
                        Spacer(Modifier.height(8.dp))
                        Text("Taken ${formatTime(parseInstant(snap.takenAt))}", style = MaterialTheme.typography.bodySmall)
                    }
                }
                SnapshotUi.Hidden -> {}
            }
        },
    )
}

@Composable
private fun SensorRow(label: String, value: String?) {
    Row(Modifier.fillMaxWidth()) {
        Text(label, Modifier.weight(1f))
        if (value != null) Text(value, fontWeight = FontWeight.SemiBold)
        else Text("Sensor fault", color = StatusColors.bad, fontWeight = FontWeight.SemiBold)
    }
}
