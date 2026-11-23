from dataclasses import dataclass

from automation import Sensors, Settings
from cloud import SyncResult
from main import Worker
from zones import parse_zones

GRID = parse_zones({
    "A": [[0.0, 0.0], [0.5, 0.0], [0.5, 0.5], [0.0, 0.5]],
    "B": [[0.5, 0.0], [1.0, 0.0], [1.0, 0.5], [0.5, 0.5]],
    "C": [[0.0, 0.5], [0.5, 0.5], [0.5, 1.0], [0.0, 1.0]],
    "D": [[0.5, 0.5], [1.0, 0.5], [1.0, 1.0], [0.5, 1.0]],
})
PERSON_IN_A = {"conf": 0.9, "x1": 140, "y1": 80, "x2": 180, "y2": 200}   # bottom-centre (0.25, 0.42)
PERSON_IN_C = {"conf": 0.9, "x1": 140, "y1": 300, "x2": 180, "y2": 400}
WARM_DARK = Sensors(temperature_c=30, co2_ppm=600, ldr=500, age_s=1)
TICK = 0.5


class Image:
    shape = (480, 640, 3)


@dataclass
class Frame:
    image: object
    timestamp: float
    seq: int


class FakeCamera:
    def __init__(self):
        self.ok = True
        self.seq = 0

    def get_latest(self):
        if not self.ok:
            return None
        self.seq += 1  # a new frame every step
        return Frame(Image(), 0.0, self.seq)


class FakeDetector:
    def __init__(self):
        self.people = []
        self.calls = 0

    def detect(self, image):
        self.calls += 1
        return list(self.people)


class FakeCloud:
    def __init__(self, sensors=WARM_DARK, settings=Settings()):
        self.calls = []
        self.fail = False
        self.sensors = sensors
        self.settings = settings

    def sync(self, camera_ok, fps, zones=None, auto=None, camera_moved=False, snapshot_jpeg=None):
        call = {"camera_ok": camera_ok, "fps": fps, "zones": zones, "auto": auto}
        if camera_moved:
            call["camera_moved"] = True
        if snapshot_jpeg:
            call["snapshot_jpeg"] = snapshot_jpeg
        self.calls.append(call)
        if self.fail:
            return None
        return SyncResult(self.settings, self.sensors, getattr(self, "assignment", None),
                          getattr(self, "snapshot_requested", False))


def make(cloud=None):
    cam, det = FakeCamera(), FakeDetector()
    cloud = cloud or FakeCloud()
    return Worker(cam, det, cloud, GRID, sync_interval_s=2.0), cam, det, cloud


def run(w, start, end):
    t = start
    while t < end - 1e-9:
        w.step(t)
        t += TICK
    return end


def test_no_upload_during_startup_warm_up():
    w, cam, det, cloud = make()
    run(w, 0, 4.5)                       # warm-up = confirm 3 s + 2 s
    assert cloud.calls == []
    w.step(5.0)
    assert len(cloud.calls) == 1 and cloud.calls[0]["camera_ok"] is True
    assert set(cloud.calls[0]["zones"]) == {"A", "B", "C", "D"}


def test_camera_down_at_start_reports_health_without_zones():
    w, cam, det, cloud = make()
    cam.ok = False
    w.step(0)
    assert cloud.calls == [{"camera_ok": False, "fps": 0.0, "zones": None, "auto": None}]


def test_syncs_every_2_seconds():
    w, cam, det, cloud = make()
    run(w, 0, 15)
    assert len(cloud.calls) == 5         # at 5, 7, 9, 11, 13


def test_T06_person_in_zone_a_warm_and_dark_turns_on_fan1_light1():
    w, cam, det, cloud = make()
    run(w, 0, 6)                         # warm-up, gets sensors from the first sync at t=5
    det.people = [PERSON_IN_A]
    run(w, 6, 12)
    last = cloud.calls[-1]
    assert last["zones"]["A"] == {"occupied": True, "person_count": 1}
    assert last["auto"] == [True, False, False, False, True, False, False, False]


def test_T09_people_in_a_and_c():
    w, cam, det, cloud = make()
    det.people = [PERSON_IN_A, PERSON_IN_C]
    run(w, 0, 12)
    assert cloud.calls[-1]["auto"] == [True, False, True, False, True, False, True, False]


def test_restart_with_people_present_never_uploads_off():
    """Worker restarts while people sit in A: the very first upload already says occupied."""
    w, cam, det, cloud = make()
    det.people = [PERSON_IN_A]
    run(w, 0, 6)
    assert cloud.calls[0]["zones"]["A"]["occupied"] is True


def test_T10_camera_outage_freezes_and_does_not_vacate_on_return():
    w, cam, det, cloud = make()
    det.people = [PERSON_IN_A]
    run(w, 0, 10)
    assert w.tracker.occupied()["A"]
    auto_before = list(w.auto)

    cam.ok = False                       # camera down for 10 minutes
    t = run(w, 10, 610)
    assert all(c["zones"] is None for c in cloud.calls if not c["camera_ok"])
    assert w.auto == auto_before
    assert det.calls == 20               # detector not called while down

    cam.ok = True                        # back, but the first frames miss the person
    det.people = []
    run(w, t, t + 10)
    assert w.tracker.occupied()["A"]     # outage was missing data, not an empty room
    assert cloud.calls[-1]["auto"] == auto_before


def test_T07_vacates_after_vacant_off_s_from_server_settings():
    w, cam, det, cloud = make(FakeCloud(settings=Settings(vacant_off_s=30)))
    det.people = [PERSON_IN_A]
    t = run(w, 0, 10)
    det.people = []
    t = run(w, t, t + 25)
    assert w.tracker.occupied()["A"]
    run(w, t, t + 10)
    assert not w.tracker.occupied()["A"]
    assert cloud.calls[-1]["auto"] == [False] * 8


def test_cloud_failures_do_not_crash_and_sensors_go_stale():
    w, cam, det, cloud = make()
    run(w, 0, 6)                         # one good sync
    assert w.sensors_now(6).temperature_c == 30
    cloud.fail = True
    run(w, 6, 200)
    assert w.sensors_now(200).age_s > 120          # → treated as missing by decide()
    det.people = [PERSON_IN_A]
    run(w, 200, 210)
    assert w.auto[0] and w.auto[4]                  # missing-sensor fallbacks: ON


def test_same_frame_is_not_processed_twice():
    w, cam, det, cloud = make()
    frame = Frame(Image(), 0.0, 1)
    cam.get_latest = lambda: frame
    run(w, 0, 3)
    assert det.calls == 1


# ---------- P10: assignment from the server, camera moved ----------

from align import FAILS_BEFORE_MOVED, IDENTITY, RECHECK_S, Reference, ZoneAligner  # noqa: E402


def test_P10_assignment_from_server_drives_auto():
    w, cam, det, cloud = make()
    cloud.assignment = ((1, "fan", "A"), (2, "light", "A"), (3, "fan", "B"), (4, "fan", "C"),
                        (5, "light", "B"), (6, "light", "C"), (7, "fan", "D"), (8, "light", None))
    det.people = [PERSON_IN_A]
    run(w, 0, 20)
    assert w.assignment == cloud.assignment
    assert w.auto[:2] == [True, True] and w.auto[7] is False
    assert cloud.calls[-1]["auto"][:2] == [True, True]


def test_P10_camera_moved_holds_and_reports_then_recovers():
    results = [(IDENTITY, 200)] + [(None, 2)] * FAILS_BEFORE_MOVED + [(IDENTITY, 200)] * 50
    est = lambda ref, img: results.pop(0)  # noqa: E731
    cam, det, cloud = FakeCamera(), FakeDetector(), FakeCloud()
    w = Worker(cam, det, cloud, GRID, sync_interval_s=2.0, aligner=ZoneAligner(GRID, Reference(None, None), est))
    det.people = [PERSON_IN_A]
    run(w, 0, 20)
    assert w.auto[0] is True and not w.camera_moved
    det.people = []                                  # room looks empty, but the camera moved
    run(w, 20, 60 + RECHECK_S * (FAILS_BEFORE_MOVED - 1) + 3)  # fails at 60, 65, 70 s → moved
    assert w.camera_moved
    moved_calls = [c for c in cloud.calls if c.get("camera_moved")]
    assert moved_calls and all(c["camera_ok"] is False and c["zones"] is None for c in moved_calls)
    assert w.auto[0] is True                         # held, never switched off (rule 5)
    run(w, 400, 470)                                 # view matches again
    assert not w.camera_moved


def test_P10_one_failed_check_does_not_hold_or_report_offline():
    # Someone in front of the lens for a moment: one failed check must not flap "camera offline".
    results = [(IDENTITY, 200), (None, 2), (IDENTITY, 200)] + [(IDENTITY, 200)] * 50
    est = lambda ref, img: results.pop(0)  # noqa: E731
    cam, det, cloud = FakeCamera(), FakeDetector(), FakeCloud()
    w = Worker(cam, det, cloud, GRID, sync_interval_s=2.0, aligner=ZoneAligner(GRID, Reference(None, None), est))
    det.people = [PERSON_IN_A]
    run(w, 0, 75)                         # check at 0 ok, at 60 fails, re-check at 65 ok
    assert not w.aligner.holding and not w.camera_moved
    assert all(c["camera_ok"] is True for c in cloud.calls)


def test_P10_two_failed_checks_hold_without_reporting_moved():
    results = [(IDENTITY, 200), (None, 2), (None, 2), (IDENTITY, 200)] + [(IDENTITY, 200)] * 50
    est = lambda ref, img: results.pop(0)  # noqa: E731
    cam, det, cloud = FakeCamera(), FakeDetector(), FakeCloud()
    w = Worker(cam, det, cloud, GRID, sync_interval_s=2.0, aligner=ZoneAligner(GRID, Reference(None, None), est))
    det.people = [PERSON_IN_A]
    run(w, 0, 68)                         # fails at 60 and 65 → holding
    assert w.aligner.holding and not w.camera_moved
    assert cloud.calls[-1]["camera_ok"] is False and "camera_moved" not in cloud.calls[-1]
    run(w, 68, 80)                        # re-check at 70 succeeds
    assert not w.aligner.holding and cloud.calls[-1]["camera_ok"] is True


# ---------- P11: snapshot on request ----------

def test_P11_snapshot_sent_once_when_requested():
    w, cam, det, cloud = make()
    made = []
    w.snapshot_maker = lambda img, zones, people, occ, counts: made.append(1) or "/9j/" + "A" * 200
    run(w, 0, 10)
    assert not any("snapshot_jpeg" in c for c in cloud.calls)      # nobody asked
    cloud.snapshot_requested = True
    run(w, 10, 14)
    cloud.snapshot_requested = False
    run(w, 14, 30)
    sent = [c for c in cloud.calls if "snapshot_jpeg" in c]
    assert len(sent) == 1 and len(made) == 1
    assert sent[0]["camera_ok"] is True


def test_P11_snapshot_rate_limited_and_never_while_camera_down():
    w, cam, det, cloud = make()
    w.snapshot_maker = lambda *a: "/9j/" + "A" * 200
    cloud.snapshot_requested = True
    run(w, 0, 30)                     # asked on every sync for 25 s
    assert 1 <= len([c for c in cloud.calls if "snapshot_jpeg" in c]) <= 3   # at most 1 per 10 s
    cam.ok = False
    n = len([c for c in cloud.calls if "snapshot_jpeg" in c])
    run(w, 30, 50)
    assert len([c for c in cloud.calls if "snapshot_jpeg" in c]) == n


def test_P11_snapshot_failure_does_not_break_the_loop():
    w, cam, det, cloud = make()

    def boom(*a):
        raise RuntimeError("encoder")

    w.snapshot_maker = boom
    cloud.snapshot_requested = True
    run(w, 0, 20)
    assert cloud.calls and not any("snapshot_jpeg" in c for c in cloud.calls)
