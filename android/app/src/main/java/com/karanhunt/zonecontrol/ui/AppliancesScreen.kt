package com.karanhunt.zonecontrol.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.karanhunt.zonecontrol.data.Relay
import com.karanhunt.zonecontrol.domain.Source
import com.karanhunt.zonecontrol.domain.canRemoteControl
import com.karanhunt.zonecontrol.domain.isPending
import com.karanhunt.zonecontrol.domain.target
import com.karanhunt.zonecontrol.domain.zoneLabel
import com.karanhunt.zonecontrol.domain.requested
import com.karanhunt.zonecontrol.domain.source
import com.karanhunt.zonecontrol.ui.theme.StatusColors

/** FR-A3, FR-A4: 8 cards with requested vs actual, source, pending, remote buttons. */
@Composable
fun AppliancesScreen(state: RoomUiState, onRemote: (Int, Boolean) -> Unit, onAuto: (Int) -> Unit = {}) {
    val automation = state.settings?.automationEnabled == true
    val canControl = canRemoteControl(state.settings) && state.online

    if (state.relays.isEmpty()) {
        MessageState("No appliances", "This room has no relays configured.")
        return
    }
    LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Text(
                if (automation) "Automation is on. ON / OFF forces a device; Auto gives it back to the camera. " +
                    "Changing the automation switch ends all forced devices."
                else "Remote control: changes are applied by the ESP32 within a few seconds.",
                style = MaterialTheme.typography.bodyMedium,
            )
        }
        items(state.relays, key = { it.channel }) { r ->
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

@Composable
private fun ApplianceCard(
    relay: Relay, automation: Boolean, pending: Boolean, canControl: Boolean,
    onRemote: (Boolean) -> Unit, onAuto: () -> Unit,
) {
    val req = requested(relay, automation)
    val src = source(relay, automation)
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(relay.name, style = MaterialTheme.typography.titleMedium)
                    Text(zoneLabel(relay.zoneKey) + " · relay ${relay.channel}", style = MaterialTheme.typography.bodySmall)
                }
                AssistChip(onClick = {}, label = { Text(src.label) })
            }
            Spacer(Modifier.padding(4.dp))
            Row {
                StateLabel("Requested", req, Modifier.weight(1f))
                StateLabel("Actual", relay.actualOn, Modifier.weight(1f))
            }
            if (pending) {
                Text("Pending… waiting for the ESP32", color = StatusColors.warn, style = MaterialTheme.typography.bodySmall)
            }
            if (src == Source.MANUAL) {
                Text("Forced ON by the wall switch", style = MaterialTheme.typography.bodySmall)
            }
            Spacer(Modifier.padding(4.dp))
            val on = target(relay, automation)
            val forced = automation && relay.overrideOn != null
            Row {
                Button(onClick = { onRemote(true) }, enabled = canControl && !(on && (forced || !automation))) { Text("ON") }
                Spacer(Modifier.width(12.dp))
                OutlinedButton(onClick = { onRemote(false) }, enabled = canControl && !(!on && (forced || !automation))) { Text("OFF") }
                if (automation) {
                    Spacer(Modifier.width(12.dp))
                    OutlinedButton(onClick = onAuto, enabled = canControl && forced) { Text("Auto") }
                }
            }
        }
    }
}

@Composable
private fun StateLabel(label: String, on: Boolean, modifier: Modifier) {
    Column(modifier) {
        Text(label, style = MaterialTheme.typography.labelMedium)
        Text(
            if (on) "ON" else "OFF",
            fontWeight = FontWeight.Bold,
            color = if (on) StatusColors.ok else MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}
