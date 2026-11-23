import threading
import time

from camera import Camera
from occupancy import OccupancyTracker


# ---------- camera.py with a fake capture ----------

class FakeCapture:
    def __init__(self, frames: int, opened: bool = True):
        self.left = frames
        self.opened = opened
        self.released = threading.Event()

    def isOpened(self):
        return self.opened

    def read(self):
        if self.left <= 0:
            return False, None
        self.left -= 1
        time.sleep(0.001)
        return True, f"frame-{self.left}"

    def release(self):
        self.released.set()


def wait_for(cond, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_camera_keeps_only_the_latest_frame():
    cap = FakeCapture(frames=50)
    cam = Camera("rtsp://x", open_fn=lambda s: cap, reconnect_s=60).start()
    try:
        assert wait_for(cap.released.is_set)        # stream "ended" after 50 frames
        f = cam.get_latest()
        assert f is not None and f.image == "frame-0" and f.seq == 50
    finally:
        cam.stop()


def test_camera_reconnects_after_failure():
    caps = [FakeCapture(0, opened=False), FakeCapture(5)]
    opened = []

    def open_fn(src):
        opened.append(src)
        return caps.pop(0) if caps else FakeCapture(0, opened=False)

    cam = Camera(0, open_fn=open_fn, reconnect_s=0.05).start()
    try:
        assert wait_for(lambda: cam.get_latest() is not None)
        assert len(opened) >= 2
    finally:
        cam.stop()


def test_camera_ok_goes_false_when_frames_get_stale():
    now = [100.0]
    cap = FakeCapture(frames=1)
    cam = Camera(0, open_fn=lambda s: cap, reconnect_s=60, stale_s=5, clock=lambda: now[0]).start()
    try:
        assert wait_for(cap.released.is_set)
        assert cam.camera_ok
        now[0] = 106.0
        assert not cam.camera_ok
        assert cam.get_latest() is None
    finally:
        cam.stop()


# ---------- calibrate.py click logic ----------

def test_resume_restarts_vacancy_timer_for_occupied_zones():
    tr = OccupancyTracker()
    t = 0.0
    while t < 10:
        tr.update({"A": 1}, t, 3, 120)
        t += 0.5
    tr.update({"B": 1}, 10, 3, 120)      # B starts a confirm streak
    tr.resume(600)                        # camera back after a long outage
    tr.update({}, 600.5, 3, 120)
    assert tr.occupied()["A"]             # not vacated by the outage
    tr.update({}, 720, 3, 120)
    assert not tr.occupied()["A"]         # vacant_off_s after recovery
    assert tr.zones["B"].first_seen is None
