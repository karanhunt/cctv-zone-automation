"""P6.2 — Vision worker main loop (PRD Appendix A.4).

    python main.py                 # normal run (RTSP_URL, SUPABASE_URL, VISION_DEVICE_KEY from .env)
    python main.py --debug         # with a local preview window (q to quit)
    python main.py --source 0      # webcam instead of the CCTV, for testing

Every processed frame: detect → zones → occupancy → automation.decide.
Every 2 s: vision-sync with camera health, zones and auto[8].

Safety rules implemented here:
- Camera down → occupancy/auto are not updated and only camera_ok=false is sent
  (server keeps old values). When frames return, the outage is not treated as an
  empty room (OccupancyTracker.resume).
- Start-up warm-up: zones/auto are not uploaded until frames have been processed for
  occupied_confirm_s + 2 s, so a worker restart never switches appliances off on
  people who are sitting there.
- Network errors never crash the loop (cloud.py returns None; retried next sync).
- Camera nudged (P10.3): zones follow small shifts (align.py); if the view no longer
  matches, it is handled like a camera outage (hold) and reported as camera_moved.
- Zone → relay assignment comes from the server (set in the PC setup app, P10.1).
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from align import ZoneAligner
from automation import CHANNELS, DEFAULT_ASSIGNMENT, Assignment, Sensors, Settings, decide
from occupancy import GAP_TOLERANCE_S, OccupancyTracker
from zones import Zones, count_people

log = logging.getLogger("worker")

SYNC_INTERVAL_S = 2.0
DEFAULT_MAX_FPS = 4.0


class _Frame(Protocol):
    image: Any
    timestamp: float
    seq: int


class _Camera(Protocol):
    def get_latest(self) -> _Frame | None: ...


class _Detector(Protocol):
    def detect(self, image: Any) -> list[dict[str, float]]: ...


class _Cloud(Protocol):
    def sync(self, camera_ok: bool, fps: float | None, zones: Any = None, auto: Any = None,
             camera_moved: bool = False, snapshot_jpeg: str | None = None) -> Any: ...


@dataclass
class StepView:
    """What the last step saw — for the debug window only."""
    image: Any = None
    people: list[dict[str, float]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)


class Worker:
    def __init__(self, camera: _Camera, detector: _Detector, cloud: _Cloud | None, zones: Zones,
                 sync_interval_s: float = SYNC_INTERVAL_S, aligner: ZoneAligner | None = None) -> None:
        self.camera = camera
        self.detector = detector
        self.cloud = cloud
        self.aligner = aligner or ZoneAligner(zones, None)
        self.sync_interval_s = sync_interval_s
        self.assignment: Assignment = DEFAULT_ASSIGNMENT

        self.tracker = OccupancyTracker()
        self.settings = Settings()
        self.auto: list[bool] = [False] * CHANNELS
        self.fps: float = 0.0

        self._sensors = Sensors()
        self._sensors_at: float | None = None
        self._last_seq: int | None = None
        self._last_frame_at: float | None = None
        self._first_frame_at: float | None = None
        self._camera_was_ok: bool | None = None
        self._last_sync_at: float | None = None
        self.view = StepView()
        self._snapshot_wanted = False
        self._last_snapshot_at: float | None = None
        self.snapshot_maker: Callable[..., str | None] | None = None  # set in main(); tests use a fake

    # ---- state helpers ----

    @property
    def zones(self) -> Zones:
        """Calibrated zones, moved to follow small camera shifts."""
        return self.aligner.zones

    @property
    def camera_moved(self) -> bool:
        return self.aligner.moved

    def sensors_now(self, now: float) -> Sensors:
        """Sensors with age grown by the time since the last successful sync,
        so a long cloud outage makes them count as missing."""
        s = self._sensors
        if s.age_s is None or self._sensors_at is None:
            return s
        return replace(s, age_s=s.age_s + (now - self._sensors_at))

    def warmed_up(self, now: float) -> bool:
        return (self._first_frame_at is not None
                and now - self._first_frame_at >= self.settings.occupied_confirm_s + GAP_TOLERANCE_S)

    def _snapshot(self, now: float) -> str | None:
        """JPEG for the app if one was requested (at most one per MIN_INTERVAL_S)."""
        from snapshot import MIN_INTERVAL_S

        if not self._snapshot_wanted or self.snapshot_maker is None or self.view.image is None:
            return None
        if self._last_snapshot_at is not None and now - self._last_snapshot_at < MIN_INTERVAL_S:
            return None
        self._snapshot_wanted = False
        self._last_snapshot_at = now
        try:
            img = self.snapshot_maker(self.view.image, self.zones, self.view.people, self.tracker.occupied(),
                                      self.view.counts)
        except Exception as e:  # never let a picture break the loop
            log.warning("snapshot failed: %s", type(e).__name__)
            return None
        if img:
            log.info("snapshot sent (%d kB)", len(img) * 3 // 4 // 1024)
        return img

    # ---- one loop iteration ----

    def step(self, now: float) -> None:
        frame = self.camera.get_latest()
        if frame is not None and self.aligner.due(now):
            self.aligner.check(frame.image, now, people=self.view.people)  # mask people out
            if self.aligner.moved:
                log.warning("camera view no longer matches the zones (moved?); holding states")
        # A (possibly) moved camera is handled like an outage: hold occupancy and auto (rule 5).
        camera_ok = frame is not None and not self.aligner.holding

        if camera_ok and self._camera_was_ok is False:
            log.info("camera back; resuming occupancy without vacating")
            self.tracker.resume(now)
        if not camera_ok and self._camera_was_ok:
            log.warning("camera offline; holding occupancy and auto states")
        self._camera_was_ok = camera_ok

        if camera_ok and frame is not None and frame.seq != self._last_seq:
            self._process(frame, now)

        if self._last_sync_at is None or now - self._last_sync_at >= self.sync_interval_s:
            self._sync(now, camera_ok)

    def _process(self, frame: _Frame, now: float) -> None:
        self._last_seq = frame.seq
        h, w = frame.image.shape[:2]
        people = self.detector.detect(frame.image)
        counts = count_people(people, w, h, self.zones)
        self.tracker.update(counts, now, self.settings.occupied_confirm_s, self.settings.vacant_off_s)
        self.auto = decide(self.tracker.occupied(), self.sensors_now(now), self.settings, self.auto,
                           self.assignment)

        if self._first_frame_at is None:
            self._first_frame_at = now
        if self._last_frame_at is not None and now > self._last_frame_at:
            inst = 1.0 / (now - self._last_frame_at)
            self.fps = inst if self.fps == 0 else 0.8 * self.fps + 0.2 * inst
        self._last_frame_at = now
        self.view = StepView(frame.image, people, counts)

    def _sync(self, now: float, camera_ok: bool) -> None:
        if camera_ok and not self.warmed_up(now):
            return  # warm-up: don't upload "everyone left" right after a restart
        self._last_sync_at = now
        if self.cloud is None:
            return
        if camera_ok:
            snap = self._snapshot(now)
            if snap is not None:
                res = self.cloud.sync(True, self.fps, self.tracker.as_payload(), self.auto, snapshot_jpeg=snap)
            else:
                res = self.cloud.sync(True, self.fps, self.tracker.as_payload(), self.auto)
        elif self.camera_moved:
            res = self.cloud.sync(False, 0.0, camera_moved=True)
        else:
            res = self.cloud.sync(False, 0.0)
        if res is not None:
            if res.settings != self.settings:
                log.info("settings updated from server")
            self.settings = res.settings
            self._snapshot_wanted = bool(getattr(res, "snapshot_requested", False))
            if res.assignment is not None and res.assignment != self.assignment:
                log.info("zone/relay assignment updated from server")
                self.assignment = res.assignment
            self._sensors = res.sensors
            self._sensors_at = now


# ---------------- process entry point ----------------

def setup_logging(debug: bool) -> None:
    from config import HERE

    logs = HERE / "logs"
    logs.mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_h = logging.handlers.RotatingFileHandler(logs / "worker.log", maxBytes=2_000_000, backupCount=5,
                                                  encoding="utf-8")
    file_h.setFormatter(fmt)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    root.addHandler(file_h)
    root.addHandler(console)
    for noisy in ("urllib3", "ultralytics"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def run(worker: Worker, max_fps: float, debug: bool, clock: Callable[[], float] = time.monotonic) -> None:
    period = 1.0 / max_fps
    status_every, last_status = 30.0, 0.0
    while True:
        t0 = clock()
        worker.step(t0)

        if t0 - last_status >= status_every:
            last_status = t0
            occ = "".join(k for k, v in worker.tracker.occupied().items() if v) or "-"
            log.info("camera_ok=%s moved=%s fps=%.1f occupied=%s auto=%s", worker.camera.get_latest() is not None,
                     worker.camera_moved, worker.fps, occ, "".join("1" if a else "0" for a in worker.auto))

        if debug and worker.view.image is not None:
            import cv2

            from debug_view import draw

            status = f"fps {worker.fps:.1f}  auto {''.join('1' if a else '0' for a in worker.auto)}"
            if not worker.warmed_up(t0):
                status += "  (warming up)"
            if worker.camera_moved:
                status += "  CAMERA MOVED - re-mark zones"
            cv2.imshow("vision worker", draw(worker.view.image, worker.zones, worker.view.people,
                                             worker.tracker.occupied(), worker.view.counts, status))
            if cv2.waitKey(1) & 0xFF == ord("q"):
                return

        time.sleep(max(0.0, period - (clock() - t0)))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CCTV zone automation — vision worker")
    ap.add_argument("--debug", action="store_true", help="show a local preview window")
    ap.add_argument("--source", help="webcam index or video file instead of RTSP_URL")
    ap.add_argument("--max-fps", type=float, default=DEFAULT_MAX_FPS, help="processing rate cap (2-5)")
    ap.add_argument("--offline", action="store_true", help="don't call Supabase (local testing)")
    args = ap.parse_args(argv)

    setup_logging(args.debug)
    from camera import Camera
    from cloud import VisionCloud
    from align import Reference
    from config import ZONES_REF_PATH, load_config, load_zones, video_source
    from detector import Detector

    cfg = load_config()
    zones = load_zones()
    cloud = None
    if not args.offline:
        if not cfg.supabase_url or not cfg.device_key:
            raise SystemExit("set SUPABASE_URL and VISION_DEVICE_KEY in vision/.env (or use --offline)")
        cloud = VisionCloud(cfg.supabase_url, cfg.device_key)

    log.info("starting worker (debug=%s, max_fps=%.1f, offline=%s)", args.debug, args.max_fps, args.offline)
    camera = Camera(video_source(args.source, cfg)).start()
    detector = Detector()
    try:
        ref = Reference.load(ZONES_REF_PATH)
        log.info("zone alignment %s", "on" if ref is not None else "off (no zones_ref.npz; save zones in the setup app)")
        from snapshot import make_snapshot

        worker = Worker(camera, detector, cloud, zones, aligner=ZoneAligner(zones, ref))
        worker.snapshot_maker = make_snapshot
        run(worker, args.max_fps, args.debug)
    except KeyboardInterrupt:
        log.info("stopped by user")
    finally:
        camera.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
