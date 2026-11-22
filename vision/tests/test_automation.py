import pytest

from automation import Sensors, Settings, decide, fan_rule, light_rule

S = Settings()
OFF8 = [False] * 8
ONLY_A = {"A": True, "B": False, "C": False, "D": False}
FRESH = dict(age_s=2)


# ---------- light rule (PRD §8.3) ----------

@pytest.mark.parametrize("occ,ldr,on,expected", [
    (False, 100, True, False),     # vacant → OFF, even if dark and on
    (True, None, False, True),     # LDR missing → ON
    (True, 1000, False, True),     # off, dark (< 1200) → ON
    (True, 1500, False, False),    # off, in the band → stay OFF
    (True, 1500, True, True),      # on, in the band → stay ON
    (True, 1900, True, False),     # on, bright (> 1800) → OFF
    (True, 1800, True, True),      # exactly at off threshold → stay ON
    (True, 1200, False, False),    # exactly at on threshold → stay OFF
])
def test_light_rule(occ, ldr, on, expected):
    assert light_rule(occ, ldr, on, S) is expected


# ---------- fan rule (PRD §8.4) ----------

@pytest.mark.parametrize("occ,temp,co2,on,expected", [
    (False, 35, 2000, True, False),   # vacant → OFF
    (True, None, None, False, True),  # both sensors missing → ON
    (True, 29, 600, False, True),     # off, warm by temperature → ON
    (True, 24, 1100, False, True),    # off, warm by CO2 → ON
    (True, 27, 900, False, False),    # off, in the band → stay OFF
    (True, 27, 900, True, True),      # on, in the band → stay ON
    (True, 25, 700, True, False),     # on, cool → OFF
    (True, 25, 900, True, True),      # on, temp cool but CO2 not → stay ON
    (True, None, 700, True, False),   # temp missing counts as cool
    (True, None, 1000, False, True),  # temp missing, CO2 at on threshold → ON
    (True, 28, None, False, True),    # CO2 missing, temp at on threshold → ON
    (True, 26, None, True, False),    # CO2 missing, temp at off threshold → OFF
])
def test_fan_rule(occ, temp, co2, on, expected):
    assert fan_rule(occ, temp, co2, on, S) is expected


# ---------- decide() ----------

def test_T06_warm_and_dark_zone_a_turns_on_fan1_and_light1_only():
    auto = decide(ONLY_A, Sensors(temperature_c=30, co2_ppm=600, ldr=500, **FRESH), S, OFF8)
    assert auto == [True, False, False, False, True, False, False, False]


def test_T09_zones_a_and_c():
    occ = {"A": True, "B": False, "C": True, "D": False}
    auto = decide(occ, Sensors(temperature_c=30, co2_ppm=600, ldr=500, **FRESH), S, OFF8)
    assert auto == [True, False, True, False, True, False, True, False]


def test_T07_vacant_room_turns_everything_off():
    vacant = dict.fromkeys("ABCD", False)
    assert decide(vacant, Sensors(temperature_c=30, ldr=500, **FRESH), S, [True] * 8) == OFF8


def test_bright_and_cool_occupied_zone_stays_off():
    auto = decide(ONLY_A, Sensors(temperature_c=24, co2_ppm=500, ldr=3000, **FRESH), S, OFF8)
    assert auto == OFF8


def test_T15_hovering_temperature_does_not_chatter():
    sensors_seq = [26.5, 27.9, 26.1, 27.5, 26.9, 27.99, 26.01]
    # Starting OFF: never reaches 28 → stays OFF the whole time.
    auto = OFF8
    for t in sensors_seq:
        auto = decide(ONLY_A, Sensors(temperature_c=t, co2_ppm=500, ldr=3000, **FRESH), S, auto)
        assert auto[0] is False
    # Starting ON: never drops to 26 → stays ON the whole time.
    auto = [True] + [False] * 7
    for t in sensors_seq:
        auto = decide(ONLY_A, Sensors(temperature_c=t, co2_ppm=500, ldr=3000, **FRESH), S, auto)
        assert auto[0] is True


def test_hovering_light_does_not_chatter():
    auto = [False] * 4 + [True] + [False] * 3
    for ldr in [1300, 1700, 1250, 1790, 1500]:
        auto = decide(ONLY_A, Sensors(temperature_c=24, co2_ppm=500, ldr=ldr, **FRESH), S, auto)
        assert auto[4] is True


def test_stale_sensors_count_as_missing():
    # age 121 s → all sensors missing → occupied zone gets fan ON and light ON (fallbacks)
    auto = decide(ONLY_A, Sensors(temperature_c=20, co2_ppm=400, ldr=4000, age_s=121), S, OFF8)
    assert auto[0] is True and auto[4] is True


def test_unknown_sensor_age_counts_as_missing():
    auto = decide(ONLY_A, Sensors(temperature_c=20, co2_ppm=400, ldr=4000, age_s=None), S, OFF8)
    assert auto[0] is True and auto[4] is True


def test_T14_temperature_sensor_fault_falls_back_to_co2():
    auto = decide(ONLY_A, Sensors(temperature_c=None, co2_ppm=1200, ldr=3000, **FRESH), S, OFF8)
    assert auto[0] is True
    auto = decide(ONLY_A, Sensors(temperature_c=None, co2_ppm=500, ldr=3000, **FRESH), S, OFF8)
    assert auto[0] is False


def test_decide_does_not_mutate_previous():
    prev = [True] * 8
    decide(dict.fromkeys("ABCD", False), Sensors(**FRESH), S, prev)
    assert prev == [True] * 8


def test_decide_rejects_wrong_length():
    with pytest.raises(ValueError):
        decide(ONLY_A, Sensors(), S, [False] * 7)


def test_settings_from_server_response():
    s = Settings.from_dict({
        "automation_enabled": False, "temp_on_c": 30.0, "temp_off_c": 27.0,
        "vacant_off_s": 300, "something_new": 1,
    })
    assert s.automation_enabled is False and s.temp_on_c == 30.0 and s.vacant_off_s == 300
    assert s.co2_on_ppm == 1000  # default kept


def test_sensors_from_server_response():
    s = Sensors.from_dict({"temperature_c": 29.5, "co2_ppm": 850, "ldr": 420, "age_s": 2})
    assert s.usable() == s


# ---------- P10.1: assignment from the PC setup app ----------

from automation import DEFAULT_ASSIGNMENT, parse_assignment  # noqa: E402


def test_P10_default_assignment_is_the_old_fixed_mapping():
    assert DEFAULT_ASSIGNMENT == ((1, "fan", "A"), (2, "fan", "B"), (3, "fan", "C"), (4, "fan", "D"),
                                  (5, "light", "A"), (6, "light", "B"), (7, "light", "C"), (8, "light", "D"))


def test_P10_custom_assignment_two_fans_in_one_zone_and_an_unassigned_relay():
    assign = ((1, "fan", "A"), (2, "fan", "A"), (3, "light", "A"), (4, "light", "B"),
              (5, "fan", "C"), (6, "light", "C"), (7, "fan", "D"), (8, "light", None))
    auto = decide(ONLY_A, Sensors(temperature_c=30, co2_ppm=600, ldr=500, **FRESH), S, [True] * 8, assign)
    assert auto == [True, True, True, False, False, False, False, False]


def test_P10_parse_assignment_from_server_rows():
    rows = [{"channel": c, "kind": k, "zone_key": z} for c, k, z in DEFAULT_ASSIGNMENT]
    assert parse_assignment(rows) == DEFAULT_ASSIGNMENT
    assert parse_assignment(rows[:3] + [{"channel": 4, "kind": "fan", "zone_key": None}])[3] == (4, "fan", None)
    assert parse_assignment(None) is None
    assert parse_assignment([{"channel": 9, "kind": "fan", "zone_key": "A"}]) is None
    assert parse_assignment([{"channel": 1, "kind": "pump", "zone_key": "A"}]) is None
    assert parse_assignment([{"channel": 1, "kind": "fan", "zone_key": "E"}]) is None
    assert parse_assignment(rows[:1] * 2) is None  # duplicate channel
