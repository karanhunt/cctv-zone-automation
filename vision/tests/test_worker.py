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

    def sync(self, camera_ok, fps, zones=None, auto=None):
        self.calls.append({"camera_ok": camera_ok, "fps": fps, "zones": zones, "auto": auto})
        if self.fail:
            return None
        return SyncResult(self.settings, self.sensors)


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
