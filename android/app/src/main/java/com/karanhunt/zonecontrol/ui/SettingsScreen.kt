package com.karanhunt.zonecontrol.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.karanhunt.zonecontrol.domain.SettingsForm
import com.karanhunt.zonecontrol.domain.formatTime
import com.karanhunt.zonecontrol.domain.parseInstant
import com.karanhunt.zonecontrol.ui.theme.StatusColors
import kotlinx.coroutines.launch

/** FR-A5: edit thresholds and delays (PRD §8.5) with the same validation as the DB. */
@Composable
fun SettingsScreen(state: RoomUiState, save: suspend (SettingsForm) -> Map<String, String>) {
    val settings = state.settings
    if (settings == null) {
        MessageState("No settings", "This room has no settings row.")
        return
    }
    val original = remember(settings) { SettingsForm.from(settings) }
    var form by remember(settings.roomId) { mutableStateOf(original) }
    var errors by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var saving by remember { mutableStateOf(false) }
    var saved by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    // Another user (or this one) saved: refresh the form if it wasn't being edited.
    LaunchedEffect(original) { if (!saving) form = original }

    Column(
        Modifier.verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("Fan", style = MaterialTheme.typography.titleMedium)
        NumberField("Fan ON at or above (°C)", form.tempOnC, errors["tempOnC"], decimal = true) { form = form.copy(tempOnC = it) }
        NumberField("Fan OFF at or below (°C)", form.tempOffC, errors["tempOffC"], decimal = true) { form = form.copy(tempOffC = it) }
        NumberField("Fan ON at CO₂ (ppm)", form.co2OnPpm, errors["co2OnPpm"]) { form = form.copy(co2OnPpm = it) }
        NumberField("Fan OFF at CO₂ (ppm)", form.co2OffPpm, errors["co2OffPpm"]) { form = form.copy(co2OffPpm = it) }

        Text("Light", style = MaterialTheme.typography.titleMedium)
        NumberField("Light ON below (LDR 0–4095)", form.lightOnBelow, errors["lightOnBelow"]) { form = form.copy(lightOnBelow = it) }
        NumberField("Light OFF above (LDR 0–4095)", form.lightOffAbove, errors["lightOffAbove"]) { form = form.copy(lightOffAbove = it) }

        Text("Occupancy", style = MaterialTheme.typography.titleMedium)
        NumberField("Confirm occupied after (s, 1–30)", form.occupiedConfirmS, errors["occupiedConfirmS"]) { form = form.copy(occupiedConfirmS = it) }
        NumberField("Switch off when empty for (s, 10–1800)", form.vacantOffS, errors["vacantOffS"]) { form = form.copy(vacantOffS = it) }

        errors[""]?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        if (saved) Text("Saved", color = StatusColors.ok)

        Row {
            Button(
                enabled = !saving && form != original && state.online,
                onClick = {
                    scope.launch {
                        saving = true
                        saved = false
                        errors = save(form)
                        saved = errors.isEmpty()
                        saving = false
                    }
                },
            ) {
                if (saving) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp) else Text("Save")
            }
            Spacer(Modifier.width(12.dp))
            OutlinedButton(enabled = !saving && form != original, onClick = { form = original; errors = emptyMap() }) {
                Text("Reset")
            }
        }
        Text(
            "Last changed ${formatTime(parseInstant(settings.updatedAt))}",
            style = MaterialTheme.typography.bodySmall,
        )
    }
}

@Composable
private fun NumberField(label: String, value: String, error: String?, decimal: Boolean = false, onChange: (String) -> Unit) {
    OutlinedTextField(
        value = value,
        onValueChange = onChange,
        label = { Text(label) },
        singleLine = true,
        isError = error != null,
        supportingText = error?.let { { Text(it) } },
        keyboardOptions = KeyboardOptions(keyboardType = if (decimal) KeyboardType.Decimal else KeyboardType.Number),
        modifier = Modifier.fillMaxWidth(),
    )
}
