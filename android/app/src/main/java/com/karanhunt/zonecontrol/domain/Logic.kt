package com.karanhunt.zonecontrol.domain

import com.karanhunt.zonecontrol.data.Device
import com.karanhunt.zonecontrol.data.Relay
import com.karanhunt.zonecontrol.data.RoomSettings
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.doubleOrNull
import java.time.Duration
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

// Pure app logic (no Android, no network) — unit-tested in src/test.

const val ONLINE_WINDOW_S = 15L   // PRD §9: online if last_seen_at within 15 s
const val PENDING_AFTER_S = 5L    // FR-A3: "pending" if requested ≠ actual for > 5 s

val KOLKATA: ZoneId = ZoneId.of("Asia/Kolkata")
private val TIME_FMT = DateTimeFormatter.ofPattern("dd MMM, HH:mm:ss", Locale.ENGLISH)
private val SHORT_TIME_FMT = DateTimeFormatter.ofPattern("HH:mm", Locale.ENGLISH)

private val SHORT_OFFSET = Regex("""([+-]\d{2})(\d{2})?$""")

/**
 * Postgres timestamptz → Instant. Accepts the ISO form PostgREST returns
 * ("2026-11-05T10:00:00.123+00:00"), JS toISOString ("...Z") and Postgres text
 * ("2026-11-05 10:00:00.123+00", "+0530"). No offset → null.
 */
fun parseInstant(s: String?): Instant? {
    if (s.isNullOrBlank()) return null
    val iso = s.trim().replaceFirst(' ', 'T')
        .replace(SHORT_OFFSET) { m -> "${m.groupValues[1]}:${m.groupValues[2].ifEmpty { "00" }}" }
    return runCatching { OffsetDateTime.parse(iso).toInstant() }.getOrNull()
}

fun formatTime(i: Instant?): String = i?.atZone(KOLKATA)?.format(TIME_FMT) ?: "—"
fun formatShortTime(i: Instant): String = i.atZone(KOLKATA).format(SHORT_TIME_FMT)

fun isOnline(lastSeenAt: String?, now: Instant): Boolean {
    val seen = parseInstant(lastSeenAt) ?: return false
    return Duration.between(seen, now).seconds < ONLINE_WINDOW_S
}

// ---------- relays (PRD §8.1) ----------

/** K11: while automation is on, an app override wins over the camera's decision. */
fun target(r: Relay, automationEnabled: Boolean): Boolean =
    if (automationEnabled) r.overrideOn ?: r.autoOn else r.remoteOn

/** What the relay should be: wall switch ON wins, else target. */
fun requested(r: Relay, automationEnabled: Boolean): Boolean = r.manualOn || target(r, automationEnabled)

enum class Source(val label: String) { MANUAL("Manual ON"), AUTO("Auto"), OVERRIDE("App override"), REMOTE("Remote") }

fun source(r: Relay, automationEnabled: Boolean): Source = when {
    r.manualOn -> Source.MANUAL
    automationEnabled && r.overrideOn != null -> Source.OVERRIDE
    automationEnabled -> Source.AUTO
    else -> Source.REMOTE
}

fun isPending(r: Relay, automationEnabled: Boolean, now: Instant): Boolean {
    if (requested(r, automationEnabled) == r.actualOn) return false
    val since = parseInstant(r.updatedAt) ?: return true
    // Compare whole durations: .seconds truncates, so 5.9 s would not count as "> 5 s".
    return Duration.between(since, now) > Duration.ofSeconds(PENDING_AFTER_S)
}

/** FR-A4: remote buttons only work when automation is off. */
fun canRemoteControl(settings: RoomSettings?): Boolean = settings != null  // K11: also while automation is on

// ---------- devices ----------

enum class CameraStatus { OK, CAMERA_OFFLINE, CAMERA_MOVED, WORKER_OFFLINE }

fun cameraStatus(vision: Device?, now: Instant): CameraStatus {
    if (vision == null || !isOnline(vision.lastSeenAt, now)) return CameraStatus.WORKER_OFFLINE
    val ok = (vision.lastReport?.get("camera_ok") as? JsonPrimitive)?.booleanOrNull
    val moved = (vision.lastReport?.get("camera_moved") as? JsonPrimitive)?.booleanOrNull
    return when {
        ok == true -> CameraStatus.OK
        moved == true -> CameraStatus.CAMERA_MOVED  // P10.3: view shifted too far to correct
        else -> CameraStatus.CAMERA_OFFLINE
    }
}

data class SensorSnapshot(
    val temperatureC: Double?,
    val co2Ppm: Double?,
    val ldr: Double?,
    val reportedAt: Instant?,
)

/** Latest sensor values from the ESP32's last report. Missing values = sensor fault. */
fun sensorsFrom(esp32: Device?): SensorSnapshot {
    val r: JsonObject? = esp32?.lastReport
    fun num(key: String) = (r?.get(key) as? JsonPrimitive)?.doubleOrNull
    val at = (r?.get("received_at") as? JsonPrimitive)?.content
    return SensorSnapshot(num("temperature_c"), num("co2_ppm"), num("ldr"), parseInstant(at))
}

// ---------- settings form (PRD §8.5, same rules as the DB check constraints) ----------

data class SettingsForm(
    val tempOnC: String = "",
    val tempOffC: String = "",
    val co2OnPpm: String = "",
    val co2OffPpm: String = "",
    val lightOnBelow: String = "",
    val lightOffAbove: String = "",
    val occupiedConfirmS: String = "",
    val vacantOffS: String = "",
) {
    companion object {
        fun from(s: RoomSettings) = SettingsForm(
            tempOnC = trimNumber(s.tempOnC),
            tempOffC = trimNumber(s.tempOffC),
            co2OnPpm = s.co2OnPpm.toString(),
            co2OffPpm = s.co2OffPpm.toString(),
            lightOnBelow = s.lightOnBelow.toString(),
            lightOffAbove = s.lightOffAbove.toString(),
            occupiedConfirmS = s.occupiedConfirmS.toString(),
            vacantOffS = s.vacantOffS.toString(),
        )

        private fun trimNumber(d: Double): String =
            if (d == Math.floor(d)) d.toLong().toString() else d.toString()
    }
}

data class ValidSettings(
    val tempOnC: Double,
    val tempOffC: Double,
    val co2OnPpm: Int,
    val co2OffPpm: Int,
    val lightOnBelow: Int,
    val lightOffAbove: Int,
    val occupiedConfirmS: Int,
    val vacantOffS: Int,
)

sealed interface Validation {
    data class Ok(val value: ValidSettings) : Validation
    /** Field name → message. */
    data class Errors(val errors: Map<String, String>) : Validation
}

fun validate(f: SettingsForm): Validation {
    val e = linkedMapOf<String, String>()
    // Temperatures are numeric(4,1) in the DB: allow at most one decimal place, otherwise
    // Postgres rounds (26.04 → 26.0) and the order check can fail after saving.
    // BigDecimal also rejects "NaN", "Infinity" and "28d", which toDoubleOrNull accepts.
    fun dbl(name: String, v: String): Double? {
        val d = v.trim().toBigDecimalOrNull()
        when {
            d == null -> e[name] = "Enter a number"
            d.stripTrailingZeros().scale() > 1 -> e[name] = "Use at most 1 decimal place"
            else -> return d.toDouble()
        }
        return null
    }
    fun int(name: String, v: String) = v.trim().toIntOrNull().also { if (it == null) e[name] = "Enter a whole number" }

    val tOn = dbl("tempOnC", f.tempOnC)
    val tOff = dbl("tempOffC", f.tempOffC)
    val cOn = int("co2OnPpm", f.co2OnPpm)
    val cOff = int("co2OffPpm", f.co2OffPpm)
    val lOn = int("lightOnBelow", f.lightOnBelow)
    val lOff = int("lightOffAbove", f.lightOffAbove)
    val conf = int("occupiedConfirmS", f.occupiedConfirmS)
    val vac = int("vacantOffS", f.vacantOffS)

    if (tOn != null && tOff != null) {
        if (tOff >= tOn) e["tempOffC"] = "Must be below the ON temperature"
        if (tOff < 0) e["tempOffC"] = "Must be 0 °C or more"
        if (tOn > 60) e["tempOnC"] = "Must be 60 °C or less"
    }
    if (cOn != null && cOff != null) {
        if (cOff >= cOn) e["co2OffPpm"] = "Must be below the ON level"
        if (cOff < 300) e["co2OffPpm"] = "Must be 300 ppm or more"
        if (cOn > 5000) e["co2OnPpm"] = "Must be 5000 ppm or less"
    }
    if (lOn != null && lOff != null) {
        if (lOn >= lOff) e["lightOnBelow"] = "Must be below the OFF level"
        if (lOn < 0) e["lightOnBelow"] = "Must be 0 or more"
        if (lOff > 4095) e["lightOffAbove"] = "Must be 4095 or less"
    }
    if (conf != null && conf !in 1..30) e["occupiedConfirmS"] = "Must be 1–30 s"
    if (vac != null && vac !in 10..1800) e["vacantOffS"] = "Must be 10–1800 s"

    if (e.isNotEmpty()) return Validation.Errors(e)
    return Validation.Ok(ValidSettings(tOn!!, tOff!!, cOn!!, cOff!!, lOn!!, lOff!!, conf!!, vac!!))
}

// ---------- history ----------

fun describeEvent(kind: String, channel: Int?, source: String?, details: JsonObject?): String {
    val name = (details?.get("name") as? JsonPrimitive)?.content ?: channel?.let { "Relay $it" } ?: "Relay"
    fun flag(key: String) = (details?.get(key) as? JsonPrimitive)?.booleanOrNull
    return when (kind) {
        "relay_on" -> "$name switched ON"
        "relay_off" -> "$name switched OFF"
        "remote_changed" -> "$name requested ${if (flag("remote_on") == true) "ON" else "OFF"}" +
            if (source == "system") " (automation turned off)" else ""
        "override_changed" -> when (flag("override_on")) {
            true -> "$name forced ON from the app"
            false -> "$name forced OFF from the app"
            null -> "$name back to automatic" + if (source == "system") " (automation switched)" else ""
        }
        "automation_toggled" -> "Automation turned ${if (flag("automation_enabled") == true) "ON" else "OFF"}"
        "settings_changed" -> "Settings changed: " + (details?.keys?.joinToString() ?: "")
        "mapping_changed" -> "Zone and relay assignment changed on the PC"
        else -> kind
    }
}

/** Error text for the UI: Supabase Auth codes → plain words, otherwise the first line of the message. */
fun friendlyError(message: String?, type: String?): String {
    val msg = message?.lineSequence()?.firstOrNull()?.trim()?.take(200)
    return when {
        msg.isNullOrBlank() -> "Something went wrong (${type ?: "unknown error"})"
        "invalid_credentials" in msg || "Invalid login credentials" in msg -> "Wrong email or password."
        "email_not_confirmed" in msg -> "This email is not confirmed yet. Ask the admin to confirm it."
        "over_request_rate_limit" in msg || "rate limit" in msg.lowercase() -> "Too many attempts. Wait a minute and try again."
        "timeout" in msg.lowercase() || "Unable to resolve host" in msg -> "Can't reach the server. Check the internet connection."
        else -> msg
    }
}

/** "Zone A", or "No zone" for a relay the camera does not control (P10.1). */
fun zoneLabel(zoneKey: String?): String = if (zoneKey.isNullOrBlank()) "No zone" else "Zone $zoneKey"

fun sourceLabel(source: String?): String = when (source) {
    "manual" -> "Wall switch"
    "auto" -> "Automation"
    "remote" -> "Remote"
    "app" -> "App"
    "system" -> "System"
    else -> ""
}

// ---------- camera snapshot (P11) ----------

const val SNAPSHOT_WAIT_S = 25L

/** The snapshot answers our request if it was taken at or after the request time. */
fun snapshotAnswers(requestedAt: Instant, takenAt: String?): Boolean {
    val taken = parseInstant(takenAt) ?: return false
    return !taken.isBefore(requestedAt.minusSeconds(2))  // allow small clock differences
}
