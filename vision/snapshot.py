"""P11 — One small JPEG for the app's "Show camera" button (sent only on request).

The picture is shrunk to SNAPSHOT_WIDTH and has the zones, detected people and per-zone
counts drawn on it, so staff can check the system at a glance. Nothing is saved to disk.
"""

from __future__ import annotations

import base64
from collections.abc import Iterable, Mapping
from typing import Any

from zones import Zones

SNAPSHOT_WIDTH = 640
JPEG_QUALITY = 60
MAX_B64_CHARS = 400_000  # server limit
MIN_INTERVAL_S = 10.0    # at most one snapshot per 10 s


def make_snapshot(image: Any, zones: Zones, people: Iterable[Mapping[str, float]] = (),
                  occupied: Mapping[str, bool] | None = None, counts: Mapping[str, int] | None = None,
                  label: str = "") -> str | None:
    """Base64 JPEG of the frame with the overlay, or None if it can't be made small enough."""
    import cv2

    from debug_view import draw

    out = draw(image, zones, people, occupied, counts, label)
    h, w = out.shape[:2]
    if w > SNAPSHOT_WIDTH:
        out = cv2.resize(out, (SNAPSHOT_WIDTH, round(h * SNAPSHOT_WIDTH / w)), interpolation=cv2.INTER_AREA)
    for q in (JPEG_QUALITY, 45, 30):
        ok, jpg = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, q])
        if ok:
            b64 = base64.b64encode(jpg.tobytes()).decode("ascii")
            if len(b64) <= MAX_B64_CHARS:
                return b64
    return None
