from occupancy import OccupancyTracker

CONFIRM = 3
VACANT = 120
TICK = 0.5  # 2 FPS
EMPTY = {"A": 0, "B": 0, "C": 0, "D": 0}
ONE_IN_A = {"A": 1, "B": 0, "C": 0, "D": 0}


def run(tracker: OccupancyTracker, counts: dict[str, int], start: float, end: float) -> float:
    """Feed the same counts every TICK from start (inclusive) to end (exclusive); return end."""
    t = start
    while t < end - 1e-9:
        tracker.update(counts, t, CONFIRM, VACANT)
        t += TICK
    return end


def test_starts_vacant():
    tr = OccupancyTracker()
    tr.update(EMPTY, 0.0, CONFIRM, VACANT)
    assert tr.occupied() == {"A": False, "B": False, "C": False, "D": False}


def test_brief_appearance_does_not_occupy():
    tr = OccupancyTracker()
    t = run(tr, ONE_IN_A, 0, 1.5)      # seen for 1.5 s
    run(tr, EMPTY, t, 30)              # then gone
    assert not tr.occupied()["A"]


def test_three_seconds_of_presence_occupies():
    tr = OccupancyTracker()
    run(tr, ONE_IN_A, 0, 3.0)
    assert not tr.occupied()["A"]      # 2.5 s so far
    tr.update(ONE_IN_A, 3.0, CONFIRM, VACANT)
    assert tr.occupied()["A"]
    assert tr.zones["A"].person_count == 1
    assert not tr.occupied()["B"]


def test_short_gaps_do_not_reset_the_confirm_streak():
    tr = OccupancyTracker()
    t = run(tr, ONE_IN_A, 0, 1.5)
    t = run(tr, EMPTY, t, 3.0)         # 1.5 s gap (< 2 s)
    tr.update(ONE_IN_A, t, CONFIRM, VACANT)
    assert tr.occupied()["A"]


def test_long_gap_resets_the_confirm_streak():
    tr = OccupancyTracker()
    t = run(tr, ONE_IN_A, 0, 2.0)
    t = run(tr, EMPTY, t, 5.0)         # 3.5 s gap since last seen (> 2 s)
    tr.update(ONE_IN_A, t, CONFIRM, VACANT)
    assert not tr.occupied()["A"]      # streak restarted at t=5


def test_T08_person_hidden_5s_does_not_vacate():
    tr = OccupancyTracker()
    t = run(tr, ONE_IN_A, 0, 10)
    assert tr.occupied()["A"]
    t = run(tr, EMPTY, t, t + 5)
    assert tr.occupied()["A"]
    assert tr.zones["A"].person_count == 0   # raw count still reported


def test_T07_vacates_after_vacant_off_s():
    tr = OccupancyTracker()
    t = run(tr, ONE_IN_A, 0, 10)       # last seen at 9.5
    t = run(tr, EMPTY, t, 9.5 + VACANT)
    assert tr.occupied()["A"]           # 119.5 s of absence
    tr.update(EMPTY, 9.5 + VACANT, CONFIRM, VACANT)
    assert not tr.occupied()["A"]


def test_re_entering_after_vacant_needs_confirm_again():
    tr = OccupancyTracker()
    t = run(tr, ONE_IN_A, 0, 10)
    t = run(tr, EMPTY, t, 200)
    assert not tr.occupied()["A"]
    tr.update(ONE_IN_A, t, CONFIRM, VACANT)
    assert not tr.occupied()["A"]


def test_settings_change_applies_immediately():
    tr = OccupancyTracker()
    run(tr, ONE_IN_A, 0, 10)
    tr.update(EMPTY, 40, CONFIRM, 30)  # vacant_off_s lowered to 30 in the app
    assert not tr.occupied()["A"]


def test_T09_independent_zones():
    tr = OccupancyTracker()
    run(tr, {"A": 1, "B": 0, "C": 2, "D": 0}, 0, 5)
    assert tr.occupied() == {"A": True, "B": False, "C": True, "D": False}


def test_payload_shape_matches_api_contract():
    tr = OccupancyTracker()
    run(tr, {"A": 2, "B": 0, "C": 0, "D": 0}, 0, 5)
    assert tr.as_payload()["A"] == {"occupied": True, "person_count": 2}
    assert set(tr.as_payload()) == {"A", "B", "C", "D"}
