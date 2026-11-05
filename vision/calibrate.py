"""P5.3 — Zone calibration tool (FR-V5).

Grabs one live frame and lets you click the 4 corners of zone A, then B, C, D.
Saves normalised (0–1) polygons to zones.json and shows the result for confirmation.

    python calibrate.py                  # uses RTSP_URL from .env
    python calibrate.py --source 0       # webcam, for trying it out
    python calibrate.py --source room.jpg

Keys: left-click = add corner · Backspace = undo · r = restart · Enter = save · Esc = quit
Tip: put the zone edges where seat rows meet the floor — the person point is the
bottom-centre of their box (feet/chair level).
"""

from __future__ import annotations

import argparse
import sys
import time

from zones import ZONE_KEYS, Point, Zones

CORNERS = 4
WINDOW = "calibrate zones"


def normalise(px: int, py: int, w: int, h: int) -> Point:
    return (min(max(px / w, 0.0), 1.0), min(max(py / h, 0.0), 1.0))


class Clicks:
    """Collects corners zone by zone. Pure state, testable without a window."""

    def __init__(self) -> None:
        self.zones: Zones = {}
        self.current: list[Point] = []

    @property
    def zone(self) -> str | None:
        return ZONE_KEYS[len(self.zones)] if len(self.zones) < len(ZONE_KEYS) else None

    @property
    def done(self) -> bool:
        return self.zone is None

    def add(self, p: Point) -> None:
        if self.done:
            return
        self.current.append(p)
        if len(self.current) == CORNERS:
            self.zones[self.zone] = self.current  # type: ignore[index]
            self.current = []

    def undo(self) -> None:
        if self.current:
            self.current.pop()
        elif self.zones:
            last = ZONE_KEYS[len(self.zones) - 1]
            self.current = self.zones.pop(last)[:-1]

    def reset(self) -> None:
        self.zones, self.current = {}, []


def grab_frame(source: str | int):
    from camera import Camera

    if isinstance(source, str) and not source.startswith("rtsp") and source.lower().endswith(
            (".jpg", ".jpeg", ".png", ".bmp")):
        import cv2

        img = cv2.imread(source)
        if img is None:
            raise SystemExit(f"could not read image {source}")
        return img
    cam = Camera(source).start()
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            f = cam.get_latest()
            if f is not None:
                return f.image
            time.sleep(0.2)
    finally:
        cam.stop()
    raise SystemExit("no frame from the camera within 20 s — check the source")


def main(argv: list[str] | None = None) -> int:
    import cv2
    import numpy as np

    from config import ZONES_PATH, load_config, save_zones, video_source
    from debug_view import draw

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", help="webcam index, video/image file (default: RTSP_URL from .env)")
    args = ap.parse_args(argv)

    image = grab_frame(video_source(args.source, load_config()))
    h, w = image.shape[:2]
    clicks = Clicks()

    def on_mouse(event, x, y, _flags, _param):
        if event == cv2.EVENT_LBUTTONDOWN:
            clicks.add(normalise(x, y, w, h))

    cv2.namedWindow(WINDOW)
    cv2.setMouseCallback(WINDOW, on_mouse)
    while True:
        view = draw(image, clicks.zones)
        for x, y in clicks.current:
            cv2.circle(view, (int(x * w), int(y * h)), 5, (0, 0, 255), -1)
        if len(clicks.current) > 1:
            pts = np.array([(int(x * w), int(y * h)) for x, y in clicks.current], dtype=np.int32)
            cv2.polylines(view, [pts], False, (0, 0, 255), 1)
        msg = (f"Zone {clicks.zone}: click corner {len(clicks.current) + 1}/{CORNERS}"
               if not clicks.done else "All zones set - Enter to save, Backspace to undo")
        cv2.putText(view, msg, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        cv2.imshow(WINDOW, view)

        key = cv2.waitKey(30) & 0xFF
        if key == 27:  # Esc
            print("quit without saving")
            cv2.destroyAllWindows()
            return 1
        if key == 8:  # Backspace
            clicks.undo()
        elif key == ord("r"):
            clicks.reset()
        elif key in (10, 13) and clicks.done:
            save_zones(clicks.zones)
            print(f"saved {ZONES_PATH.name} — commit it (it contains no secrets)")
            cv2.imshow(WINDOW, draw(image, clicks.zones))
            print("showing the saved zones; press any key to close")
            cv2.waitKey(0)
            cv2.destroyAllWindows()
            return 0


if __name__ == "__main__":
    sys.exit(main())
