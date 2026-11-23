"""P10.3 — Keep the zones in place when the camera is nudged.

When zones are saved, the setup app stores *reference features* of that frame: ORB
keypoint positions + descriptors (numbers only — no picture is saved, rule 8) in
`zones_ref.npz`. The worker compares the live frame with them every CHECK_EVERY_S:

- small shift / rotation  → the zone polygons are moved with the estimated transform;
- a picture too dark/blank to judge (night, lights off) is skipped, not counted;
- HOLD_AFTER_FAILS failed checks in a row → `holding`: the worker stops updating occupancy at once (rule 5) and
  re-checks every RECHECK_S;
- FAILS_BEFORE_MOVED failures in a row → `moved`: reported as camera_ok=false,
  camera_moved=true, and the apps say "Camera moved — re-mark zones".

Pure geometry (`transform_zones`, `acceptable`) has no OpenCV; matching does.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zones import Point, Zones

WORK_WIDTH = 640           # features are computed on a frame resized to this width
N_FEATURES = 1500
MIN_FEATURES = 25          # fewer keypoints in a frame → too dark/blank to judge
MIN_INLIERS = 15           # fewer matching points → can't trust the estimate
RATIO = 0.75               # Lowe ratio test
MAX_SHIFT = 0.25           # beyond 25 % of the frame width/height → "moved"
MAX_ROTATION_DEG = 15.0
MAX_SCALE_CHANGE = 0.20    # zoom in/out beyond ±20 % → "moved"
FAILS_BEFORE_MOVED = 3     # consecutive bad checks before reporting "moved"
CHECK_EVERY_S = 60.0
RECHECK_S = 5.0            # after a failed check, look again sooner
HOLD_AFTER_FAILS = 2       # one bad moment (someone in front of the lens) is not enough to hold

# 2×3 affine matrix in *normalised* coordinates: [x', y'] = A @ [x, y, 1]
Affine = tuple[tuple[float, float, float], tuple[float, float, float]]
IDENTITY: Affine = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0))


# ---------------- pure geometry ----------------

def apply(m: Affine, p: Point) -> Point:
    x, y = p
    return (m[0][0] * x + m[0][1] * y + m[0][2], m[1][0] * x + m[1][1] * y + m[1][2])


def transform_zones(zones: Zones, m: Affine) -> Zones:
    """Move every polygon point with `m`, clamped to the frame (0..1)."""
    def clamp(v: float) -> float:
        return min(max(v, 0.0), 1.0)

    return {k: [(clamp(x), clamp(y)) for x, y in (apply(m, p) for p in poly)] for k, poly in zones.items()}


def describe(m: Affine) -> tuple[float, float, float, float]:
    """(scale, rotation_deg, dx, dy) of a similarity transform."""
    a, b = m[0][0], m[1][0]
    scale = math.hypot(a, b)
    rot = math.degrees(math.atan2(b, a))
    return scale, rot, m[0][2], m[1][2]


def acceptable(m: Affine) -> bool:
    """A nudge we can correct: small shift, small rotation, roughly the same zoom."""
    scale, rot, dx, dy = describe(m)
    return (abs(scale - 1.0) <= MAX_SCALE_CHANGE and abs(rot) <= MAX_ROTATION_DEG
            and abs(dx) <= MAX_SHIFT and abs(dy) <= MAX_SHIFT)


def to_normalised(m_px: Any, w: int, h: int) -> Affine:
    """Pixel-space 2×3 affine (frame w×h) → normalised-space affine."""
    a, b, tx = (float(v) for v in m_px[0])
    c, d, ty = (float(v) for v in m_px[1])
    # x_px = x*w, y_px = y*h  →  x' = (a*x*w + b*y*h + tx)/w
    return ((a, b * h / w, tx / w), (c * w / h, d, ty / h))


# ---------------- reference features ----------------

@dataclass
class Reference:
    points: Any       # (N, 2) float32, normalised keypoint positions
    descriptors: Any  # (N, 32) uint8 ORB descriptors

    def save(self, path: Path) -> None:
        import numpy as np

        np.savez_compressed(path, points=self.points, descriptors=self.descriptors)

    @staticmethod
    def load(path: Path) -> Reference | None:
        if not path.exists():
            return None
        import numpy as np

        with np.load(path) as d:
            return Reference(d["points"], d["descriptors"])


def _gray_small(image: Any) -> tuple[Any, int, int]:
    import cv2

    h, w = image.shape[:2]
    scale = WORK_WIDTH / w
    small = cv2.resize(image, (WORK_WIDTH, max(1, round(h * scale)))) if w != WORK_WIDTH else image
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY) if small.ndim == 3 else small
    return gray, gray.shape[1], gray.shape[0]


def _mask(gray: Any, people: Any, src_w: int, src_h: int) -> Any:
    """255 everywhere except over detected people (they move; the room doesn't)."""
    import numpy as np

    if not people:
        return None
    h, w = gray.shape[:2]
    m = np.full((h, w), 255, dtype=np.uint8)
    for p in people:
        x1, x2 = int(p["x1"] * w / src_w), int(p["x2"] * w / src_w)
        y1, y2 = int(p["y1"] * h / src_h), int(p["y2"] * h / src_h)
        m[max(0, y1):max(0, y2), max(0, x1):max(0, x2)] = 0
    return m


def features(image: Any, people: Any = ()) -> Reference | None:
    """ORB features of a frame (normalised positions), ignoring areas covered by `people`
    (pixel boxes). None if the frame has too little texture to judge."""
    import cv2
    import numpy as np

    gray, w, h = _gray_small(image)
    orb = cv2.ORB_create(nfeatures=N_FEATURES)
    kps, des = orb.detectAndCompute(gray, _mask(gray, people, image.shape[1], image.shape[0]))
    if des is None or len(kps) < MIN_FEATURES:
        return None
    pts = np.array([(k.pt[0] / w, k.pt[1] / h) for k in kps], dtype=np.float32)
    return Reference(pts, des)


def estimate(ref: Reference, image: Any, people: Any = ()) -> tuple[Affine | None, int]:
    """Transform from the reference frame to `image` (normalised), and the inlier count."""
    import cv2
    import numpy as np

    cur = features(image, people)
    if cur is None:
        return None, -1  # too dark / blank to judge (night, lights off, covered): not a failure
    matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
    pairs = matcher.knnMatch(ref.descriptors, cur.descriptors, k=2)
    good = [m for m, *rest in pairs if rest and m.distance < RATIO * rest[0].distance]
    if len(good) < MIN_INLIERS:
        return None, len(good)
    _, w, h = _gray_small(image)
    src = np.float32([ref.points[m.queryIdx] * (w, h) for m in good])
    dst = np.float32([cur.points[m.trainIdx] * (w, h) for m in good])
    m_px, inliers = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=4.0)
    n = int(inliers.sum()) if inliers is not None else 0
    if m_px is None or n < MIN_INLIERS:
        return None, n
    return to_normalised(m_px, w, h), n


# ---------------- tracker used by the worker ----------------

class ZoneAligner:
    """Holds the calibrated zones and moves them when the camera shifts a little."""

    def __init__(self, base_zones: Zones, ref: Reference | None, estimator=None) -> None:
        self.estimator = estimator or estimate
        self.base = base_zones
        self.ref = ref
        self.zones = base_zones
        self.transform: Affine = IDENTITY
        self.moved = False
        self.fails = 0
        self.last_check: float | None = None
        self.last_inliers = 0

    @property
    def enabled(self) -> bool:
        return self.ref is not None

    @property
    def holding(self) -> bool:
        """Checks failed repeatedly: don't trust the zones until a check succeeds."""
        return self.fails >= HOLD_AFTER_FAILS

    def due(self, now: float) -> bool:
        every = RECHECK_S if self.fails else CHECK_EVERY_S
        return self.enabled and (self.last_check is None or now - self.last_check >= every)

    def check(self, image: Any, now: float, estimator=None, people: Any = ()) -> None:
        self.last_check = now
        if self.ref is None:
            return
        est = estimator or self.estimator
        m, n = est(self.ref, image, people) if est is estimate else est(self.ref, image)
        self.last_inliers = n
        if n < 0:
            return  # can't tell from this picture; keep the current state
        if m is not None and acceptable(m):
            self.fails = 0
            self.moved = False
            if m != self.transform:
                self.transform = m
                self.zones = transform_zones(self.base, m)
            return
        self.fails += 1
        if self.fails >= FAILS_BEFORE_MOVED:
            self.moved = True
