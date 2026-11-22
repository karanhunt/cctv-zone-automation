"""P5.4 — Map detected people to zones A–D (PRD §7, FR-V4). Pure logic, no I/O.

Zone polygons are normalised (0–1) and come from zones.json (written by calibrate.py).
A person's position is the bottom-centre of their bounding box. A point on a shared
edge counts for the first zone in A, B, C, D order, so nobody is counted twice.
Points outside every polygon are ignored.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

ZONE_KEYS: tuple[str, ...] = ("A", "B", "C", "D")

Point = tuple[float, float]
Polygon = list[Point]
Zones = dict[str, Polygon]


def parse_zones(data: Mapping[str, object]) -> Zones:
    """Validate zones.json: keys from A–D, each a polygon of ≥ 3 points in 0..1.

    A zone may be missing or [] (not used in this room, P10.2); at least one must be drawn.
    """
    extra = set(data) - set(ZONE_KEYS)
    if extra:
        raise ValueError(f"zones.json: unknown zone(s) {sorted(extra)}; use {ZONE_KEYS}")
    zones: Zones = {}
    for key in ZONE_KEYS:
        raw = data.get(key, [])
        if isinstance(raw, Sequence) and len(raw) == 0:
            zones[key] = []
            continue
        if not isinstance(raw, Sequence) or len(raw) < 3:
            raise ValueError(f"zone {key}: need a list of at least 3 [x, y] points")
        poly: Polygon = []
        for p in raw:
            if not (isinstance(p, Sequence) and len(p) == 2):
                raise ValueError(f"zone {key}: point {p!r} is not [x, y]")
            x, y = float(p[0]), float(p[1])
            if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                raise ValueError(f"zone {key}: point {p!r} is outside 0..1")
            poly.append((x, y))
        zones[key] = poly
    if not any(zones.values()):
        raise ValueError("zones.json: draw at least one zone")
    return zones


def person_point(box: Mapping[str, float], frame_w: int, frame_h: int) -> Point:
    """Bottom-centre of a box in pixels → normalised (x, y)."""
    return ((box["x1"] + box["x2"]) / 2 / frame_w, box["y2"] / frame_h)


def _on_segment(p: Point, a: Point, b: Point, eps: float = 1e-9) -> bool:
    (px, py), (ax, ay), (bx, by) = p, a, b
    cross = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    if abs(cross) > eps:
        return False
    return min(ax, bx) - eps <= px <= max(ax, bx) + eps and min(ay, by) - eps <= py <= max(ay, by) + eps


def point_in_polygon(p: Point, poly: Polygon) -> bool:
    """True if p is inside poly or on its edge (ray casting)."""
    n = len(poly)
    if n < 3:
        return False  # zone not used
    for i in range(n):
        if _on_segment(p, poly[i], poly[(i + 1) % n]):
            return True
    x, y = p
    inside = False
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            x_cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < x_cross:
                inside = not inside
    return inside


def zone_of(p: Point, zones: Zones) -> str | None:
    for key in ZONE_KEYS:
        if point_in_polygon(p, zones.get(key, [])):
            return key
    return None


def count_people(
    boxes: Iterable[Mapping[str, float]], frame_w: int, frame_h: int, zones: Zones
) -> dict[str, int]:
    """Number of people per zone. People outside all zones are ignored."""
    counts = dict.fromkeys(ZONE_KEYS, 0)
    for box in boxes:
        key = zone_of(person_point(box, frame_w, frame_h), zones)
        if key is not None:
            counts[key] += 1
    return counts
