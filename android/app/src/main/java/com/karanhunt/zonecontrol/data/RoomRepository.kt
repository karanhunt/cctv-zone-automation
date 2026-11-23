package com.karanhunt.zonecontrol.data

import com.karanhunt.zonecontrol.domain.ValidSettings
import io.github.jan.supabase.SupabaseClient
import io.github.jan.supabase.postgrest.from
import io.github.jan.supabase.postgrest.postgrest
import io.github.jan.supabase.postgrest.rpc
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import io.github.jan.supabase.postgrest.query.Columns
import io.github.jan.supabase.postgrest.query.Order
import io.github.jan.supabase.postgrest.query.filter.FilterOperator
import io.github.jan.supabase.realtime.PostgresAction
import io.github.jan.supabase.realtime.channel
import io.github.jan.supabase.realtime.decodeRecord
import io.github.jan.supabase.realtime.postgresChangeFlow
import io.github.jan.supabase.realtime.realtime
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.emitAll
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.merge
import kotlinx.coroutines.withContext
import java.time.Instant

sealed interface RoomChange {
    data class RelayChanged(val relay: Relay) : RoomChange
    data class ZoneChanged(val zone: Zone) : RoomChange
    data class SettingsChanged(val settings: RoomSettings) : RoomChange
}

/**
 * All reads/writes for the app go straight to Supabase with the user's session;
 * RLS limits them to the user's room (PRD K5). The app may only write
 * relays.remote_on and room_settings (FR-C3).
 */
class RoomRepository(private val supabase: SupabaseClient) {

    /** RLS returns only rooms the user is a member of. v1 = one room. */
    suspend fun myRoom(): Room? =
        supabase.from("rooms").select { order("name", Order.ASCENDING); limit(1) }.decodeList<Room>().firstOrNull()

    suspend fun relays(roomId: String): List<Relay> =
        supabase.from("relays").select {
            filter { eq("room_id", roomId) }
            order("channel", Order.ASCENDING)
        }.decodeList()

    suspend fun zones(roomId: String): List<Zone> =
        supabase.from("zones").select {
            filter { eq("room_id", roomId) }
            order("key", Order.ASCENDING)
        }.decodeList()

    suspend fun settings(roomId: String): RoomSettings? =
        supabase.from("room_settings").select { filter { eq("room_id", roomId) } }
            .decodeList<RoomSettings>().firstOrNull()

    /** Explicit columns: selecting key_hash (or *) is denied by the column grant. */
    suspend fun devices(roomId: String): List<Device> =
        supabase.from("devices").select(Columns.raw(Device.COLUMNS)) {
            filter { eq("room_id", roomId) }
        }.decodeList()

    suspend fun events(roomId: String, offset: Long, limit: Long): List<EventLog> =
        supabase.from("event_logs").select {
            filter { eq("room_id", roomId) }
            order("created_at", Order.DESCENDING)
            range(offset, offset + limit - 1)
        }.decodeList()

    suspend fun sensorHistory(roomId: String, since: Instant): List<SensorReading> =
        supabase.from("sensor_readings").select(Columns.raw("id,temperature_c,co2_ppm,ldr,recorded_at")) {
            filter {
                eq("room_id", roomId)
                gte("recorded_at", since.toString())
            }
            order("recorded_at", Order.ASCENDING)
            limit(2000)
        }.decodeList()

    /** K11: force a relay while automation is on (null = back to automatic). */
    suspend fun setOverride(roomId: String, channel: Int, on: Boolean?) {
        supabase.from("relays").update(buildJsonObject {
            if (on == null) put("override_on", kotlinx.serialization.json.JsonNull) else put("override_on", on)
        }) {
            filter {
                eq("room_id", roomId)
                eq("channel", channel)
            }
        }
    }

    suspend fun setRemote(roomId: String, channel: Int, on: Boolean) {
        supabase.from("relays").update({ set("remote_on", on) }) {
            filter {
                eq("room_id", roomId)
                eq("channel", channel)
            }
        }
    }

    /** Turning it off copies auto_on → remote_on in a DB trigger (K8). */
    /** P11: ask the classroom PC for one snapshot (server function checks membership). */
    suspend fun requestSnapshot(roomId: String) {
        supabase.postgrest.rpc("request_snapshot", buildJsonObject { put("p_room_id", roomId) })
    }

    suspend fun snapshot(roomId: String): Snapshot? =
        supabase.from("snapshots").select { filter { eq("room_id", roomId) } }
            .decodeList<Snapshot>().firstOrNull()

    suspend fun setAutomation(roomId: String, enabled: Boolean) {
        supabase.from("room_settings").update({ set("automation_enabled", enabled) }) {
            filter { eq("room_id", roomId) }
        }
    }

    suspend fun saveSettings(roomId: String, s: ValidSettings) {
        supabase.from("room_settings").update({
            set("temp_on_c", s.tempOnC)
            set("temp_off_c", s.tempOffC)
            set("co2_on_ppm", s.co2OnPpm)
            set("co2_off_ppm", s.co2OffPpm)
            set("light_on_below", s.lightOnBelow)
            set("light_off_above", s.lightOffAbove)
            set("occupied_confirm_s", s.occupiedConfirmS)
            set("vacant_off_s", s.vacantOffS)
        }) {
            filter { eq("room_id", roomId) }
        }
    }

    /** Live updates for relays, zones and settings (FR-A7). Unsubscribes when collection stops. */
    fun changes(roomId: String): Flow<RoomChange> = flow {
        val ch = supabase.channel("room-$roomId")
        val relays = ch.postgresChangeFlow<PostgresAction.Update>(schema = "public") {
            table = "relays"
            filter("room_id", FilterOperator.EQ, roomId)
        }.map { RoomChange.RelayChanged(it.decodeRecord<Relay>()) }
        val zones = ch.postgresChangeFlow<PostgresAction.Update>(schema = "public") {
            table = "zones"
            filter("room_id", FilterOperator.EQ, roomId)
        }.map { RoomChange.ZoneChanged(it.decodeRecord<Zone>()) }
        val settings = ch.postgresChangeFlow<PostgresAction.Update>(schema = "public") {
            table = "room_settings"
            filter("room_id", FilterOperator.EQ, roomId)
        }.map { RoomChange.SettingsChanged(it.decodeRecord<RoomSettings>()) }
        ch.subscribe()
        try {
            emitAll(merge(relays, zones, settings))
        } finally {
            withContext(NonCancellable) { supabase.realtime.removeChannel(ch) }
        }
    }
}
