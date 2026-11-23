package com.karanhunt.zonecontrol.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

// Rows of the Supabase tables (PRD §11). Timestamps are kept as ISO strings and
// parsed in domain/Logic.kt.

@Serializable
data class Room(val id: String, val name: String)

@Serializable
data class Relay(
    @SerialName("room_id") val roomId: String,
    val channel: Int,
    val name: String,
    val kind: String,
    /** null = not controlled by the camera (P10.1: assignment is set on the PC app). */
    @SerialName("zone_key") val zoneKey: String? = null,
    @SerialName("remote_on") val remoteOn: Boolean,
    @SerialName("auto_on") val autoOn: Boolean,
    /** K11: forced ON/OFF from the app while automation is on; null = follow automation. */
    @SerialName("override_on") val overrideOn: Boolean? = null,
    @SerialName("manual_on") val manualOn: Boolean,
    @SerialName("actual_on") val actualOn: Boolean,
    @SerialName("updated_at") val updatedAt: String,
)

@Serializable
data class Zone(
    @SerialName("room_id") val roomId: String,
    val key: String,
    val occupied: Boolean,
    @SerialName("person_count") val personCount: Int,
    @SerialName("updated_at") val updatedAt: String,
)

@Serializable
data class RoomSettings(
    @SerialName("room_id") val roomId: String,
    @SerialName("automation_enabled") val automationEnabled: Boolean,
    @SerialName("temp_on_c") val tempOnC: Double,
    @SerialName("temp_off_c") val tempOffC: Double,
    @SerialName("co2_on_ppm") val co2OnPpm: Int,
    @SerialName("co2_off_ppm") val co2OffPpm: Int,
    @SerialName("light_on_below") val lightOnBelow: Int,
    @SerialName("light_off_above") val lightOffAbove: Int,
    @SerialName("occupied_confirm_s") val occupiedConfirmS: Int,
    @SerialName("vacant_off_s") val vacantOffS: Int,
    @SerialName("updated_at") val updatedAt: String,
)

/** Never includes key_hash — app users can't read it (RLS column grant). */
@Serializable
data class Device(
    val id: String,
    @SerialName("room_id") val roomId: String,
    val kind: String,
    val name: String,
    val firmware: String? = null,
    @SerialName("last_seen_at") val lastSeenAt: String? = null,
    @SerialName("last_report") val lastReport: JsonObject? = null,
) {
    companion object {
        const val COLUMNS = "id,room_id,kind,name,firmware,last_seen_at,last_report"
    }
}

@Serializable
data class EventLog(
    val id: Long,
    @SerialName("room_id") val roomId: String,
    val kind: String,
    val channel: Int? = null,
    val source: String? = null,
    @SerialName("user_id") val userId: String? = null,
    val details: JsonObject? = null,
    @SerialName("created_at") val createdAt: String,
)

@Serializable
data class SensorReading(
    val id: Long,
    @SerialName("temperature_c") val temperatureC: Double? = null,
    @SerialName("co2_ppm") val co2Ppm: Int? = null,
    val ldr: Int? = null,
    @SerialName("recorded_at") val recordedAt: String,
)

/** P11: the latest camera snapshot of the room (only on request; erased after 10 min). */
@Serializable
data class Snapshot(
    @SerialName("requested_at") val requestedAt: String? = null,
    @SerialName("taken_at") val takenAt: String? = null,
    @SerialName("image_jpeg") val imageJpeg: String? = null,
)
