package com.karanhunt.zonecontrol.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.Card
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.karanhunt.zonecontrol.data.SensorReading
import com.karanhunt.zonecontrol.domain.describeEvent
import com.karanhunt.zonecontrol.domain.formatShortTime
import com.karanhunt.zonecontrol.domain.formatTime
import com.karanhunt.zonecontrol.domain.parseInstant
import com.karanhunt.zonecontrol.domain.sourceLabel
import java.time.Instant
import java.util.Locale

/** FR-A6: event log (newest first, paged) + 24 h sensor charts. Times in Asia/Kolkata. */
@Composable
fun HistoryScreen(vm: HistoryViewModel, online: Boolean) {
    val s by vm.state.collectAsStateWithLifecycle()

    LaunchedEffect(Unit) { vm.reload() }   // fresh events each time the tab is opened (P7.4)
    LaunchedEffect(online) { if (online && s.error != null) vm.reload() }

    when {
        s.loading -> LoadingState("Loading history…")
        s.error != null && s.events.isEmpty() -> MessageState("Couldn't load history", s.error, "Retry", vm::reload)
        else -> LazyColumn(contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                Text("Last 24 hours", style = MaterialTheme.typography.titleMedium)
            }
            item { SensorChart("Temperature (°C)", s.sensors, Color(0xFFE65100)) { it.temperatureC } }
            item { SensorChart("CO₂ (ppm)", s.sensors, Color(0xFF6A1B9A)) { it.co2Ppm?.toDouble() } }
            item { SensorChart("Light (LDR)", s.sensors, Color(0xFFF9A825)) { it.ldr?.toDouble() } }
            item {
                Text("Events", style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 8.dp))
            }
            if (s.events.isEmpty()) {
                item { Text("No events yet.", style = MaterialTheme.typography.bodyMedium) }
            }
            items(s.events, key = { it.id }) { e ->
                Column(Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
                    Text(describeEvent(e.kind, e.channel, e.source, e.details), style = MaterialTheme.typography.bodyLarge)
                    Text(
                        formatTime(parseInstant(e.createdAt)) +
                            sourceLabel(e.source).let { if (it.isEmpty()) "" else " · $it" },
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
                HorizontalDivider()
            }
            if (!s.endReached) {
                item {
                    TextButton(onClick = vm::loadMore, enabled = !s.loadingMore, modifier = Modifier.fillMaxWidth()) {
                        Text(if (s.loadingMore) "Loading…" else "Load more")
                    }
                }
            }
        }
    }
}

/** Minimal line chart (no chart library). Gaps (null = sensor fault) break the line. */
@Composable
private fun SensorChart(title: String, rows: List<SensorReading>, color: Color, value: (SensorReading) -> Double?) {
    val points = rows.mapNotNull { r -> parseInstant(r.recordedAt)?.let { t -> t to value(r) } }
    val values = points.mapNotNull { it.second }
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(12.dp)) {
            Row {
                Text(title, style = MaterialTheme.typography.labelLarge, modifier = Modifier.weight(1f))
                if (values.isNotEmpty()) {
                    Text(
                        String.format(Locale.ENGLISH, "min %.0f · max %.0f", values.min(), values.max()),
                        style = MaterialTheme.typography.labelSmall,
                    )
                }
            }
            if (values.size < 2) {
                Text("Not enough data yet", style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(vertical = 24.dp))
                return@Column
            }
            val t0 = points.first().first.epochSecond.toDouble()
            val t1 = maxOf(points.last().first.epochSecond.toDouble(), t0 + 1)
            val lo = values.min()
            val hi = maxOf(values.max(), lo + 1e-6)
            val grid = MaterialTheme.colorScheme.outlineVariant
            Canvas(Modifier.fillMaxWidth().height(120.dp).padding(top = 8.dp)) {
                drawLine(grid, Offset(0f, size.height), Offset(size.width, size.height))
                val path = Path()
                var penDown = false
                for ((t, v) in points) {
                    if (v == null) { penDown = false; continue }
                    val x = ((t.epochSecond - t0) / (t1 - t0) * size.width).toFloat()
                    val y = (size.height - (v - lo) / (hi - lo) * size.height).toFloat()
                    if (penDown) path.lineTo(x, y) else path.moveTo(x, y)
                    penDown = true
                }
                drawPath(path, color, style = Stroke(width = 3f))
            }
            Row {
                Text(formatShortTime(points.first().first), style = MaterialTheme.typography.labelSmall, modifier = Modifier.weight(1f))
                Text(formatShortTime(Instant.ofEpochSecond(t1.toLong())), style = MaterialTheme.typography.labelSmall)
            }
        }
    }
}
