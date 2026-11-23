package com.karanhunt.zonecontrol.domain

import com.karanhunt.zonecontrol.data.Device
import com.karanhunt.zonecontrol.data.Relay
import com.karanhunt.zonecontrol.data.RoomSettings
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.time.Instant

class LogicTest {

    private val now: Instant = Instant.parse("2026-11-05T10:00:00Z")

    /** Postgres timestamptz text as PostgREST returns it, `seconds` before [now]. */
    private fun ago(seconds: Double): String {
        val t = now.minusMillis((seconds * 1000).toLong())
        return t.atOffset(java.time.ZoneOffset.UTC).toString().replace("Z", "+00:00")
    }

    private fun relay(
        remote: Boolean = false,
        auto: Boolean = false,
        manual: Boolean = false,
        actual: Boolean = false,
        updatedAt: String = ago(0.0),
    ) = Relay(
        roomId = "room", channel = 1, name = "Fan A", kind = "fan", zoneKey = "A",
        remoteOn = remote, autoOn = auto, manualOn = manual, actualOn = actual, updatedAt = updatedAt,
    )

    private fun settings(automation: Boolean) = RoomSettings(
        roomId = "room", automationEnabled = automation,
        tempOnC = 28.0, tempOffC = 26.0, co2OnPpm = 1000, co2OffPpm = 800,
        lightOnBelow = 1200, lightOffAbove = 1800, occupiedConfirmS = 3, vacantOffS = 120,
        updatedAt = ago(0.0),
    )

    private fun device(kind: String, lastSeenAt: String?, report: JsonObject?) = Device(
        id = "dev", roomId = "room", kind = kind, name = kind, lastSeenAt = lastSeenAt, lastReport = report,
    )

    // ---------- parseInstant ----------

    @Test fun parseInstant_postgres_offset_format() {
        assertEquals(Instant.parse("2026-11-05T10:00:00.123Z"), parseInstant("2026-11-05T10:00:00.123+00:00"))
    }

    @Test fun parseInstant_microseconds_and_other_offsets() {
        assertEquals(Instant.parse("2026-11-05T10:00:00.123456Z"), parseInstant("2026-11-05T10:00:00.123456+00:00"))
        assertEquals(Instant.parse("2026-11-05T04:30:00Z"), parseInstant("2026-11-05T10:00:00+05:30"))
    }

    @Test fun parseInstant_edge_function_iso_z_format() {
        // received_at in last_report comes from JS toISOString().
        assertEquals(Instant.parse("2026-11-05T10:00:00.123Z"), parseInstant("2026-11-05T10:00:00.123Z"))
    }

    @Test fun parseInstant_postgres_text_format_with_space_and_short_offset() {
        assertEquals(Instant.parse("2026-11-05T10:00:00.5Z"), parseInstant("2026-11-05 10:00:00.5+00"))
        assertEquals(Instant.parse("2026-11-05T04:30:00Z"), parseInstant("2026-11-05 10:00:00+0530"))
    }

    @Test fun parseInstant_null_blank_garbage_give_null() {
        assertNull(parseInstant(null))
        assertNull(parseInstant(""))
        assertNull(parseInstant("   "))
        assertNull(parseInstant("yesterday"))
        assertNull(parseInstant("2026-13-45T99:00:00+00:00"))
        assertNull(parseInstant("2026-11-05T10:00:00")) // no offset → ambiguous, reject
    }

    // ---------- isOnline (PRD §9: within 15 s) ----------

    @Test fun isOnline_within_15_s() {
        assertTrue(isOnline(ago(0.0), now))
        assertTrue(isOnline(ago(14.9), now))
    }

    @Test fun isOnline_offline_at_and_after_15_s() {
        assertFalse(isOnline(ago(15.0), now))
        assertFalse(isOnline(ago(60.0), now))
    }

    @Test fun isOnline_missing_or_garbage_timestamp_is_offline() {
        assertFalse(isOnline(null, now))
        assertFalse(isOnline("", now))
        assertFalse(isOnline("not a time", now))
    }

    @Test fun isOnline_small_clock_skew_into_future_counts_as_online() {
        assertTrue(isOnline(now.plusSeconds(2).toString(), now))
    }

    // ---------- target / requested / source (PRD §8.1) ----------

    @Test fun target_follows_auto_on_when_automation_enabled() {
        assertTrue(target(relay(auto = true, remote = false), automationEnabled = true))
        assertFalse(target(relay(auto = false, remote = true), automationEnabled = true))
    }

    @Test fun target_follows_remote_on_when_automation_disabled() {
        assertTrue(target(relay(auto = false, remote = true), automationEnabled = false))
        assertFalse(target(relay(auto = true, remote = false), automationEnabled = false))
    }

    @Test fun test_T04_wall_switch_on_wins_over_automation_and_app() {
        // Automation on, Python says OFF, app says OFF, wall switch ON → relay ON, shown as "Manual ON".
        val r = relay(manual = true, auto = false, remote = false)
        assertTrue(requested(r, automationEnabled = true))
        assertTrue(requested(r, automationEnabled = false))
        assertEquals(Source.MANUAL, source(r, automationEnabled = true))
        assertEquals(Source.MANUAL, source(r, automationEnabled = false))
        assertEquals("Manual ON", Source.MANUAL.label)
    }

    @Test fun test_T05_wall_switch_off_returns_to_target() {
        val r = relay(manual = false, auto = false, remote = true)
        assertFalse(requested(r, automationEnabled = true))
        assertEquals(Source.AUTO, source(r, automationEnabled = true))
        assertTrue(requested(r, automationEnabled = false))
        assertEquals(Source.REMOTE, source(r, automationEnabled = false))
    }

    @Test fun requested_is_manual_or_target_truth_table() {
        for (manual in listOf(false, true)) for (auto in listOf(false, true))
            for (remote in listOf(false, true)) for (automation in listOf(false, true)) {
                val r = relay(manual = manual, auto = auto, remote = remote)
                val expected = manual || (if (automation) auto else remote)
                assertEquals("m=$manual a=$auto r=$remote auto=$automation", expected, requested(r, automation))
            }
    }

    // ---------- isPending (FR-A3: requested ≠ actual for > 5 s) ----------

    @Test fun isPending_false_when_actual_matches_requested() {
        assertFalse(isPending(relay(remote = true, actual = true, updatedAt = ago(60.0)), false, now))
        assertFalse(isPending(relay(actual = false, updatedAt = ago(60.0)), false, now))
    }

    @Test fun isPending_false_while_mismatch_is_fresh() {
        assertFalse(isPending(relay(remote = true, actual = false, updatedAt = ago(0.0)), false, now))
        assertFalse(isPending(relay(remote = true, actual = false, updatedAt = ago(5.0)), false, now))
    }

    @Test fun isPending_true_after_more_than_5_s() {
        assertTrue(isPending(relay(remote = true, actual = false, updatedAt = ago(5.5)), false, now))
        assertTrue(isPending(relay(remote = true, actual = false, updatedAt = ago(30.0)), false, now))
    }

    @Test fun isPending_uses_automation_target_and_manual() {
        // Automation on: auto_on=ON but relay still OFF for 10 s → pending.
        assertTrue(isPending(relay(auto = true, actual = false, updatedAt = ago(10.0)), true, now))
        // Wall switch ON but ESP32 still reports OFF → pending.
        assertTrue(isPending(relay(manual = true, actual = false, updatedAt = ago(10.0)), false, now))
        // Relay ON with nothing requesting it → pending (should be switching off).
        assertTrue(isPending(relay(actual = true, updatedAt = ago(10.0)), false, now))
    }

    @Test fun isPending_unparseable_updated_at_treated_as_old() {
        assertTrue(isPending(relay(remote = true, actual = false, updatedAt = "??"), false, now))
    }

    // ---------- canRemoteControl (FR-A4) ----------

    @Test fun test_K11_remote_control_also_while_automation_on() {
        assertTrue(canRemoteControl(settings(automation = false)))
        assertTrue(canRemoteControl(settings(automation = true)))   // K11 replaces FR-A4's restriction
        assertFalse(canRemoteControl(null)) // not loaded yet
    }

    // ---------- cameraStatus (T10, T18) ----------

    @Test fun cameraStatus_ok_when_worker_online_and_camera_ok() {
        val v = device("vision", ago(2.0), buildJsonObject { put("camera_ok", true); put("fps", 5.0) })
        assertEquals(CameraStatus.OK, cameraStatus(v, now))
    }

    @Test fun test_T10_camera_offline_when_worker_reports_camera_not_ok() {
        val v = device("vision", ago(2.0), buildJsonObject { put("camera_ok", false) })
        assertEquals(CameraStatus.CAMERA_OFFLINE, cameraStatus(v, now))
    }

    @Test fun cameraStatus_missing_camera_ok_is_not_ok() {
        assertEquals(CameraStatus.CAMERA_OFFLINE, cameraStatus(device("vision", ago(2.0), null), now))
        assertEquals(CameraStatus.CAMERA_OFFLINE, cameraStatus(device("vision", ago(2.0), JsonObject(emptyMap())), now))
        assertEquals(
            CameraStatus.CAMERA_OFFLINE,
            cameraStatus(device("vision", ago(2.0), buildJsonObject { put("camera_ok", "yes") }), now),
        )
    }

    @Test fun test_T18_worker_offline_when_not_seen_for_15_s() {
        // Even if its last report said the camera was fine.
        val v = device("vision", ago(20.0), buildJsonObject { put("camera_ok", true) })
        assertEquals(CameraStatus.WORKER_OFFLINE, cameraStatus(v, now))
    }

    @Test fun test_T18_worker_offline_when_never_seen_or_missing() {
        assertEquals(CameraStatus.WORKER_OFFLINE, cameraStatus(null, now))
        assertEquals(CameraStatus.WORKER_OFFLINE, cameraStatus(device("vision", null, null), now))
    }

    // ---------- sensorsFrom (T14) ----------

    @Test fun sensorsFrom_reads_values_and_received_at() {
        val esp = device("esp32", ago(1.0), buildJsonObject {
            put("temperature_c", 27.5); put("co2_ppm", 850); put("ldr", 1500)
            put("received_at", "2026-11-05T09:59:59.000Z")
        })
        val s = sensorsFrom(esp)
        assertEquals(27.5, s.temperatureC!!, 1e-9)
        assertEquals(850.0, s.co2Ppm!!, 1e-9)
        assertEquals(1500.0, s.ldr!!, 1e-9)
        assertEquals(Instant.parse("2026-11-05T09:59:59Z"), s.reportedAt)
    }

    @Test fun test_T14_null_temperature_is_sensor_fault_others_still_shown() {
        val esp = device("esp32", ago(1.0), buildJsonObject {
            put("temperature_c", JsonNull); put("co2_ppm", 900); put("ldr", JsonNull)
            put("received_at", "2026-11-05T09:59:59.000Z")
        })
        val s = sensorsFrom(esp)
        assertNull(s.temperatureC)
        assertEquals(900.0, s.co2Ppm!!, 1e-9)
        assertNull(s.ldr)
    }

    @Test fun sensorsFrom_missing_device_or_report_gives_all_null() {
        for (s in listOf(sensorsFrom(null), sensorsFrom(device("esp32", null, null)))) {
            assertNull(s.temperatureC); assertNull(s.co2Ppm); assertNull(s.ldr); assertNull(s.reportedAt)
        }
    }

    @Test fun sensorsFrom_wrong_types_are_treated_as_fault() {
        val esp = device("esp32", ago(1.0), buildJsonObject {
            put("temperature_c", "hot"); putJsonObject("co2_ppm") { put("v", 1) }; put("received_at", "garbage")
        })
        val s = sensorsFrom(esp)
        assertNull(s.temperatureC); assertNull(s.co2Ppm); assertNull(s.ldr); assertNull(s.reportedAt)
    }

    // ---------- validate (PRD §8.5 = DB check constraints in 0001_init.sql) ----------

    private val defaults = SettingsForm(
        tempOnC = "28", tempOffC = "26", co2OnPpm = "1000", co2OffPpm = "800",
        lightOnBelow = "1200", lightOffAbove = "1800", occupiedConfirmS = "3", vacantOffS = "120",
    )

    private fun errorsOf(f: SettingsForm): Map<String, String> = when (val v = validate(f)) {
        is Validation.Errors -> v.errors
        is Validation.Ok -> emptyMap()
    }

    private fun assertOk(f: SettingsForm): ValidSettings = when (val v = validate(f)) {
        is Validation.Ok -> v.value
        is Validation.Errors -> { fail("expected Ok, got ${v.errors}"); throw AssertionError() }
    }

    private fun assertOnlyError(f: SettingsForm, field: String) =
        assertEquals("errors for $f", setOf(field), errorsOf(f).keys)

    @Test fun validate_defaults_ok() {
        assertEquals(ValidSettings(28.0, 26.0, 1000, 800, 1200, 1800, 3, 120), assertOk(defaults))
    }

    @Test fun validate_trims_whitespace_and_accepts_one_decimal() {
        val v = assertOk(defaults.copy(tempOnC = " 28.5 ", tempOffC = "26.0", vacantOffS = " 60"))
        assertEquals(28.5, v.tempOnC, 0.0)
        assertEquals(26.0, v.tempOffC, 0.0)
        assertEquals(60, v.vacantOffS)
    }

    @Test fun validate_round_trips_from_room_settings() {
        val form = SettingsForm.from(settings(automation = true).copy(tempOnC = 27.5))
        assertEquals("27.5", form.tempOnC)
        assertEquals("26", form.tempOffC)
        assertEquals(ValidSettings(27.5, 26.0, 1000, 800, 1200, 1800, 3, 120), assertOk(form))
    }

    @Test fun validate_temperature_order() {
        assertOnlyError(defaults.copy(tempOffC = "28"), "tempOffC")    // equal
        assertOnlyError(defaults.copy(tempOffC = "29"), "tempOffC")    // above
        assertOk(defaults.copy(tempOffC = "27.9"))
    }

    @Test fun validate_temperature_range_boundaries() {
        assertOk(defaults.copy(tempOffC = "0"))
        assertOnlyError(defaults.copy(tempOffC = "-0.1"), "tempOffC")
        assertOk(defaults.copy(tempOnC = "60"))
        assertOnlyError(defaults.copy(tempOnC = "60.1"), "tempOnC")
    }

    @Test fun validate_temperature_more_than_one_decimal_rejected() {
        // DB column is numeric(4,1): 26.04 would be stored as 26.0 and could break temp_off_c < temp_on_c.
        assertOnlyError(defaults.copy(tempOnC = "26.04", tempOffC = "26"), "tempOnC")
        assertOnlyError(defaults.copy(tempOffC = "25.55"), "tempOffC")
        assertOk(defaults.copy(tempOnC = "28.50"))   // trailing zero is fine
    }

    @Test fun validate_temperature_not_a_finite_number_rejected() {
        assertOnlyError(defaults.copy(tempOnC = "NaN"), "tempOnC")
        assertOnlyError(defaults.copy(tempOffC = "NaN"), "tempOffC")
        assertOnlyError(defaults.copy(tempOnC = "Infinity"), "tempOnC")
        assertOnlyError(defaults.copy(tempOffC = "-Infinity"), "tempOffC")
        assertOnlyError(defaults.copy(tempOnC = "28d"), "tempOnC")   // Java float suffix
    }

    @Test fun validate_co2_order_and_range_boundaries() {
        assertOnlyError(defaults.copy(co2OffPpm = "1000"), "co2OffPpm")
        assertOk(defaults.copy(co2OffPpm = "300"))
        assertOnlyError(defaults.copy(co2OffPpm = "299"), "co2OffPpm")
        assertOk(defaults.copy(co2OnPpm = "5000"))
        assertOnlyError(defaults.copy(co2OnPpm = "5001"), "co2OnPpm")
    }

    @Test fun validate_light_order_and_range_boundaries() {
        assertOnlyError(defaults.copy(lightOnBelow = "1800"), "lightOnBelow")
        assertOnlyError(defaults.copy(lightOnBelow = "1900"), "lightOnBelow")
        assertOk(defaults.copy(lightOnBelow = "0"))
        assertOnlyError(defaults.copy(lightOnBelow = "-1"), "lightOnBelow")
        assertOk(defaults.copy(lightOffAbove = "4095"))
        assertOnlyError(defaults.copy(lightOffAbove = "4096"), "lightOffAbove")
    }

    @Test fun validate_occupied_confirm_1_to_30() {
        assertOk(defaults.copy(occupiedConfirmS = "1"))
        assertOk(defaults.copy(occupiedConfirmS = "30"))
        assertOnlyError(defaults.copy(occupiedConfirmS = "0"), "occupiedConfirmS")
        assertOnlyError(defaults.copy(occupiedConfirmS = "31"), "occupiedConfirmS")
    }

    @Test fun validate_vacant_off_10_to_1800() {
        assertOk(defaults.copy(vacantOffS = "10"))
        assertOk(defaults.copy(vacantOffS = "1800"))
        assertOnlyError(defaults.copy(vacantOffS = "9"), "vacantOffS")
        assertOnlyError(defaults.copy(vacantOffS = "1801"), "vacantOffS")
    }

    @Test fun validate_non_numbers_and_decimals_in_whole_number_fields() {
        assertEquals("Enter a number", errorsOf(defaults.copy(tempOnC = "")).getValue("tempOnC"))
        assertEquals("Enter a number", errorsOf(defaults.copy(tempOffC = "abc")).getValue("tempOffC"))
        assertEquals("Enter a whole number", errorsOf(defaults.copy(co2OnPpm = "1000.5")).getValue("co2OnPpm"))
        assertOnlyError(defaults.copy(lightOffAbove = " "), "lightOffAbove")
        assertOnlyError(defaults.copy(occupiedConfirmS = "3s"), "occupiedConfirmS")
        assertOnlyError(defaults.copy(vacantOffS = "99999999999"), "vacantOffS") // Int overflow
    }

    @Test fun validate_reports_every_bad_field_at_once() {
        val f = SettingsForm(
            tempOnC = "70", tempOffC = "", co2OnPpm = "100", co2OffPpm = "200",
            lightOnBelow = "x", lightOffAbove = "5000", occupiedConfirmS = "0", vacantOffS = "5",
        )
        assertEquals(
            setOf("tempOffC", "co2OffPpm", "lightOnBelow", "occupiedConfirmS", "vacantOffS"),
            errorsOf(f).keys,
        )
    }

    // ---------- formatTime (Asia/Kolkata) ----------

    @Test fun formatTime_in_kolkata() {
        assertEquals("05 Nov, 15:30:00", formatTime(Instant.parse("2026-11-05T10:00:00Z")))
        assertEquals("06 Nov, 05:29:59", formatTime(Instant.parse("2026-11-05T23:59:59Z"))) // crosses midnight
        assertEquals("—", formatTime(null))
    }

    @Test fun formatShortTime_in_kolkata() {
        assertEquals("15:30", formatShortTime(Instant.parse("2026-11-05T10:00:00Z")))
    }

    // ---------- describeEvent / sourceLabel ----------

    @Test fun describeEvent_relay_on_off_uses_name_then_channel() {
        assertEquals("Fan A switched ON", describeEvent("relay_on", 1, "auto", buildJsonObject { put("name", "Fan A") }))
        assertEquals("Relay 3 switched OFF", describeEvent("relay_off", 3, "remote", null))
        assertEquals("Relay switched ON", describeEvent("relay_on", null, null, null))
    }

    @Test fun describeEvent_remote_changed() {
        val on = buildJsonObject { put("remote_on", true); put("name", "Light B") }
        val off = buildJsonObject { put("remote_on", false); put("name", "Light B") }
        assertEquals("Light B requested ON", describeEvent("remote_changed", 6, "app", on))
        assertEquals("Light B requested OFF", describeEvent("remote_changed", 6, "app", off))
    }

    @Test fun describeEvent_remote_changed_by_automation_off_copy() {
        // K8: turning automation off copies auto_on → remote_on, logged with source 'system'.
        val d = buildJsonObject { put("remote_on", true); put("name", "Fan C") }
        assertEquals("Fan C requested ON (automation turned off)", describeEvent("remote_changed", 3, "system", d))
    }

    @Test fun describeEvent_automation_toggled() {
        assertEquals("Automation turned ON",
            describeEvent("automation_toggled", null, "app", buildJsonObject { put("automation_enabled", true) }))
        assertEquals("Automation turned OFF",
            describeEvent("automation_toggled", null, "app", buildJsonObject { put("automation_enabled", false) }))
    }

    @Test fun describeEvent_settings_changed_lists_fields() {
        val d = buildJsonObject {
            putJsonObject("temp_on_c") { put("from", 28.0); put("to", 29.0) }
            putJsonObject("vacant_off_s") { put("from", 120); put("to", 300) }
        }
        assertEquals("Settings changed: temp_on_c, vacant_off_s", describeEvent("settings_changed", null, "app", d))
    }

    @Test fun describeEvent_unknown_kind_falls_back_to_kind() {
        assertEquals("something_new", describeEvent("something_new", null, null, null))
    }

    // ---------- friendlyError ----------

    @Test fun friendlyError_maps_auth_codes_to_plain_words() {
        assertEquals("Wrong email or password.", friendlyError("invalid_credentials", "AuthRestException"))
        assertEquals("Wrong email or password.", friendlyError("Invalid login credentials\nURL: …", null))
        assertEquals("This email is not confirmed yet. Ask the admin to confirm it.", friendlyError("email_not_confirmed", null))
        assertEquals("Too many attempts. Wait a minute and try again.", friendlyError("over_request_rate_limit", null))
    }

    @Test fun friendlyError_network_problems() {
        assertEquals("Can't reach the server. Check the internet connection.",
            friendlyError("Request timeout has expired [url=https://x.supabase.co/auth/v1/token]", null))
        assertEquals("Can't reach the server. Check the internet connection.",
            friendlyError("Unable to resolve host \"x.supabase.co\"", "UnknownHostException"))
    }

    @Test fun friendlyError_other_messages_first_line_and_blank_fallback() {
        assertEquals("new row violates check constraint", friendlyError("new row violates check constraint\nDETAIL: …", null))
        assertEquals("Something went wrong (IOException)", friendlyError(null, "IOException"))
        assertEquals("Something went wrong (unknown error)", friendlyError("  ", null))
    }

    // ---------- P10: editable assignment + camera moved ----------

    @Test fun cameraStatus_camera_moved_when_worker_reports_it() {
        val v = device("vision", ago(2.0), buildJsonObject { put("camera_ok", false); put("camera_moved", true) })
        assertEquals(CameraStatus.CAMERA_MOVED, cameraStatus(v, now))
        // camera_ok wins if both are set
        val ok = device("vision", ago(2.0), buildJsonObject { put("camera_ok", true); put("camera_moved", true) })
        assertEquals(CameraStatus.OK, cameraStatus(ok, now))
        // worker offline beats everything
        assertEquals(CameraStatus.WORKER_OFFLINE, cameraStatus(device("vision", ago(60.0), buildJsonObject { put("camera_moved", true) }), now))
    }

    @Test fun zoneLabel_handles_unassigned_relays() {
        assertEquals("Zone B", zoneLabel("B"))
        assertEquals("No zone", zoneLabel(null))
        assertEquals("No zone", zoneLabel(""))
    }

    @Test fun describeEvent_mapping_changed() {
        assertEquals("Zone and relay assignment changed on the PC", describeEvent("mapping_changed", null, "system", null))
    }

    @Test fun relay_row_with_null_zone_decodes() {
        val json = kotlinx.serialization.json.Json { ignoreUnknownKeys = true }
        val r = json.decodeFromString(Relay.serializer(), """{"room_id":"r","channel":8,"name":"Spare","kind":"light","zone_key":null,
            "remote_on":false,"auto_on":false,"manual_on":false,"actual_on":false,"updated_at":"2026-11-22T10:00:00+00:00"}""")
        assertNull(r.zoneKey)
    }

    // ---------- P11: camera snapshot ----------

    @Test fun snapshot_answers_only_a_picture_taken_after_the_request() {
        val asked = Instant.parse("2026-11-23T10:00:00Z")
        assertTrue(snapshotAnswers(asked, "2026-11-23T10:00:05.123+00:00"))
        assertTrue(snapshotAnswers(asked, "2026-11-23T09:59:59+00:00"))   // clock skew allowed
        assertFalse(snapshotAnswers(asked, "2026-11-23T09:55:00+00:00"))  // an older picture
        assertFalse(snapshotAnswers(asked, null))
    }

    // ---------- P12 / K11: control while automation is on ----------

    @Test fun test_K11_override_wins_over_auto_while_automation_on() {
        val forcedOff = relay(auto = true).copy(overrideOn = false)
        val forcedOn = relay(auto = false).copy(overrideOn = true)
        assertFalse(target(forcedOff, automationEnabled = true))
        assertTrue(target(forcedOn, automationEnabled = true))
        assertEquals(Source.OVERRIDE, source(forcedOn, automationEnabled = true))
        assertEquals("App override", Source.OVERRIDE.label)
    }

    @Test fun test_K11_override_ignored_when_automation_off_and_wall_switch_still_wins() {
        val r = relay(remote = false, auto = true).copy(overrideOn = true)
        assertFalse(target(r, automationEnabled = false))
        assertEquals(Source.REMOTE, source(r, automationEnabled = false))
        val wall = relay(manual = true).copy(overrideOn = false)
        assertTrue(requested(wall, automationEnabled = true))
        assertEquals(Source.MANUAL, source(wall, automationEnabled = true))
    }

    @Test fun describeEvent_override_changed() {
        assertEquals("Fan A forced ON from the app",
            describeEvent("override_changed", 1, "app", buildJsonObject { put("override_on", true); put("name", "Fan A") }))
        assertEquals("Fan A back to automatic (automation switched)",
            describeEvent("override_changed", 1, "system", buildJsonObject { put("override_on", JsonNull); put("name", "Fan A") }))
    }

    @Test fun sourceLabel_maps_every_db_source() {
        assertEquals("Wall switch", sourceLabel("manual"))
        assertEquals("Automation", sourceLabel("auto"))
        assertEquals("Remote", sourceLabel("remote"))
        assertEquals("App", sourceLabel("app"))
        assertEquals("System", sourceLabel("system"))
        assertEquals("", sourceLabel(null))
        assertEquals("", sourceLabel("other"))
    }
}
