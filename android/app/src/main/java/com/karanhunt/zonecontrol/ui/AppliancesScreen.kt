package com.karanhunt.zonecontrol.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.karanhunt.zonecontrol.data.Relay
import com.karanhunt.zonecontrol.domain.Source
import com.karanhunt.zonecontrol.domain.canRemoteControl
import com.karanhunt.zonecontrol.domain.isPending
import com.karanhunt.zonecontrol.domain.requested
import com.karanhunt.zonecontrol.domain.source
import com.karanhunt.zonecontrol.domain.zoneLabel
import com.karanhunt.zonecontrol.ui.theme.StatusColors

/**
 * FR-A3 + K11: devices grouped by zone. Each has one control:
 *   automation on  → ON · Auto · OFF  (ON/OFF force it, Auto gives it back to the camera)
 *   automation off → ON · OFF         (plain remote control)
 * and shows what is requested vs what the relay really is (rule 4).
 */
@Composable
fun AppliancesScreen(state: RoomUiState, onRemote: (Int, Boolean) -> Unit, onAuto: (Int) -> Unit = {}) {
    val automation = state.settings?.automationEnabled == true
    val canControl = canRemoteControl(state.settings) && state.online

    if (state.relays.isEmpty()) {
        MessageState("No appliances", "This room has no relays configured.")
        return
    }
    val groups = state.relays.groupBy { it.zoneKey }.toSortedMap(compareBy(nullsLast()) { it })
    val onCount = state.relays.count { it.actualOn }
    LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Text("$onCount of ${state.relays.size} appliances ON", style = MaterialTheme.typography.titleMedium)
            Text(
                if (automation) "Automation is on. Tap ON or OFF to force a device; Auto hands it back to the camera. " +
                    "Changing the automation switch ends all forced devices."
                else "Automation is off: you switch everything from here.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        groups.forEach { (zone, relays) ->
            item(key = "zone-${zone ?: "none"}") {
                Text(
                    zoneLabel(zone),
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.padding(top = 8.dp),
                )
            }
            items(relays, key = { it.channel }) { r ->
                ApplianceCard(
                    relay = r,
                    automation = automation,
                    pending = isPending(r, automation, state.now),
                    canControl = canControl && "relay-${r.channel}" !in state.busy,
                    onRemote = { on -> onRemote(r.channel, on) },
                    onAuto = { onAuto(r.channel) },
                )
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ApplianceCard(
    relay: Relay, automation: Boolean, pending: Boolean, canControl: Boolean,
    onRemote: (Boolean) -> Unit, onAuto: () -> Unit,
) {
    val req = requested(relay, automation)
    val src = source(relay, automation)
    Card(
        Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Dot(if (relay.actualOn) StatusColors.on else MaterialTheme.colorScheme.outlineVariant)
                Spacer(Modifier.width(10.dp))
                Column(Modifier.weight(1f)) {
                    Text(relay.name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                    Text(
                        "${if (relay.kind == "fan") "Fan" else "Light"} · relay ${relay.channel} · ${src.label}",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(if (relay.actualOn) "ON" else "OFF", fontWeight = FontWeight.Bold,
                        color = if (relay.actualOn) StatusColors.ok else MaterialTheme.colorScheme.onSurfaceVariant)
                    if (req != relay.actualOn) {
                        Text("asked ${if (req) "ON" else "OFF"}", style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
            if (pending) {
                Spacer(Modifier.height(6.dp))
                Text("Waiting for the ESP32…", color = StatusColors.warn, style = MaterialTheme.typography.bodySmall)
            }
            if (src == Source.MANUAL) {
                Spacer(Modifier.height(6.dp))
                Text("Held ON by the wall switch", style = MaterialTheme.typography.bodySmall, color = StatusColors.warn)
            }
            Spacer(Modifier.height(12.dp))
            // Which option is selected: automation on → override (null = Auto); off → remote_on
            val options = if (automation) listOf("ON", "Auto", "OFF") else listOf("ON", "OFF")
            val selected = when {
                automation && relay.overrideOn == true -> 0
                automation && relay.overrideOn == false -> 2
                automation -> 1
                relay.remoteOn -> 0
                else -> 1
            }
            SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
                options.forEachIndexed { i, label ->
                    SegmentedButton(
                        selected = i == selected,
                        onClick = {
                            when (label) {
                                "ON" -> onRemote(true)
                                "OFF" -> onRemote(false)
                                else -> onAuto()
                            }
                        },
                        enabled = canControl,
                        shape = SegmentedButtonDefaults.itemShape(index = i, count = options.size),
                    ) { Text(label) }
                }
            }
        }
    }
}

@Composable
private fun Dot(color: Color) {
    Box(Modifier.size(12.dp).clip(CircleShape).background(color))
}
