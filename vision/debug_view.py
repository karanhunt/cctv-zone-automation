"""Debug overlay (FR-V9): zone polygons, person boxes and per-zone state.
Shown only in a local window — frames are never saved or uploaded (rule 8)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from zones import ZONE_KEYS, Zones, person_point

GREEN = (0, 200, 0)
GREY = (160, 160, 160)
YELLOW = (0, 220, 255)
RED = (0, 0, 255)
WHITE = (255, 255, 255)


def draw(
    image: Any,
    zones: Zones,
    people: Iterable[Mapping[str, float]] = (),
    occupied: Mapping[str, bool] | None = None,
    counts: Mapping[str, int] | None = None,
    status: str = "",
) -> Any:
    import cv2
    import numpy as np

    out = image.copy()
    h, w = out.shape[:2]
    for key in ZONE_KEYS:
        if len(zones.get(key, [])) < 3:
            continue
        pts = np.array([(int(x * w), int(y * h)) for x, y in zones[key]], dtype=np.int32)
        colour = GREEN if occupied and occupied.get(key) else GREY
        cv2.polylines(out, [pts], True, colour, 2)
        cx, cy = pts.mean(axis=0).astype(int)
        label = key if counts is None else f"{key}: {counts.get(key, 0)}"
        org = (int(cx) - 20, int(cy))
        cv2.putText(out, label, org, cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 5)  # outline
        cv2.putText(out, label, org, cv2.FONT_HERSHEY_SIMPLEX, 0.8, colour, 2)

    for p in people:
        cv2.rectangle(out, (int(p["x1"]), int(p["y1"])), (int(p["x2"]), int(p["y2"])), YELLOW, 2)
        px, py = person_point(p, w, h)
        cv2.circle(out, (int(px * w), int(py * h)), 5, RED, -1)
        cv2.putText(out, f"{p.get('conf', 0):.2f}", (int(p["x1"]), int(p["y1"]) - 4),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, YELLOW, 1)

    if status:
        cv2.putText(out, status, (10, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 5)
        cv2.putText(out, status, (10, h - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.6, WHITE, 2)
    return out
