"""P5.1 — Camera reader (FR-V1, FR-V2).

A background thread reads the RTSP stream continuously and keeps ONLY the latest
frame, so the slow detector never processes a backlog of old video. If the stream
fails it reconnects every RECONNECT_S seconds. The URL (which contains the camera
password) is never logged.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

log = logging.getLogger(__name__)

RECONNECT_S = 5.0
STALE_S = 5.0  # no new frame for this long → camera_ok is False


class Capture(Protocol):
    def isOpened(self) -> bool: ...
    def read(self) -> tuple[bool, Any]: ...
    def release(self) -> None: ...


@dataclass(frozen=True)
class Frame:
    image: Any        # numpy array (BGR)
    timestamp: float  # time.monotonic() when it was read
    seq: int          # increases by 1 per frame; lets the caller skip frames it already processed


def open_capture(source: str | int) -> Capture:
    import cv2  # lazy: unit tests use a fake capture

    if isinstance(source, str) and source.startswith("rtsp"):
        # TCP is more reliable than UDP over Wi-Fi / busy LANs.
        os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
        cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG)
    elif isinstance(source, int) and os.name == "nt":
        # Windows webcams: the default (MSMF) backend took ~100 s to open on the team PC;
        # DirectShow opens in ~1 s.
        cap = cv2.VideoCapture(source, cv2.CAP_DSHOW)
    else:
        cap = cv2.VideoCapture(source)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap


class Camera:
    def __init__(
        self,
        source: str | int,
        open_fn: Callable[[str | int], Capture] = open_capture,
        reconnect_s: float = RECONNECT_S,
        stale_s: float = STALE_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._source = source
        self._open = open_fn
        self._reconnect_s = reconnect_s
        self._stale_s = stale_s
        self._clock = clock
        self._lock = threading.Lock()
        self._latest: Frame | None = None
        self._seq = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="camera", daemon=True)
        # A video file (demos/tests) plays at its own speed and loops, like a live camera.
        self._file = isinstance(source, str) and os.path.isfile(source)

    def start(self) -> Camera:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def get_latest(self) -> Frame | None:
        """Latest frame, or None if there is no recent frame (camera down)."""
        with self._lock:
            f = self._latest
        if f is None or self._clock() - f.timestamp > self._stale_s:
            return None
        return f

    @property
    def camera_ok(self) -> bool:
        return self.get_latest() is not None

    def _run(self) -> None:
        while not self._stop.is_set():
            cap = None
            try:
                cap = self._open(self._source)
                if not cap.isOpened():
                    log.warning("camera: could not open stream; retrying in %.0f s", self._reconnect_s)
                else:
                    log.info("camera: stream opened")
                    self._read_until_failure(cap)
                    log.warning("camera: stream lost; reconnecting in %.0f s", self._reconnect_s)
            except Exception as e:  # never let the thread die
                log.warning("camera: error %s; retrying in %.0f s", type(e).__name__, self._reconnect_s)
            finally:
                if cap is not None:
                    try:
                        cap.release()
                    except Exception:
                        pass
            self._stop.wait(self._reconnect_s)

    def _read_until_failure(self, cap: Capture) -> None:
        period = 0.0
        if self._file:
            import cv2

            fps = cap.get(cv2.CAP_PROP_FPS) or 10.0
            period = 1.0 / max(1.0, min(fps, 60.0))
        while not self._stop.is_set():
            ok, image = cap.read()
            if (not ok or image is None) and self._file:
                import cv2

                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)  # loop the file
                ok, image = cap.read()
            if not ok or image is None:
                return
            if period:
                self._stop.wait(period)
            with self._lock:
                self._seq += 1
                self._latest = Frame(image, self._clock(), self._seq)
