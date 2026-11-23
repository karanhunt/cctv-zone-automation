"""P5.4 — Map detected people to zones A–D (PRD §7, FR-V4). Pure logic, no I/O.

Zone polygons are normalised (0–1) and come from zones.json (drawn in the setup app, app.py step 3).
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


BOTTOM_CUT = 0.97     # a box reaching below 97 % of the frame height is cut off at the bottom
ZONE_TOLERANCE = 0.03 # a point this close (normalised) outside a zone still counts for it


def person_point(box: Mapping[str, float], frame_w: int, frame_h: int) -> Point:
    """Where a person is, normalised (x, y): the bottom-centre of their box (feet/chair).

    If the box is cut off by the bottom of the picture (person close to the camera, feet not
    visible), the bottom edge is not where they stand — use the middle of the visible body.
    """
    x = (box["x1"] + box["x2"]) / 2 / frame_w
    if box["y2"] >= BOTTOM_CUT * frame_h:
        return (x, (box["y1"] + box["y2"]) / 2 / frame_h)
    return (x, box["y2"] / frame_h)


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


def _dist_to_segment(p: Point, a: Point, b: Point) -> float:
    (px, py), (ax, ay), (bx, by) = p, a, b
    dx, dy = bx - ax, by - ay
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def distance_to_polygon(p: Point, poly: Polygon) -> float:
    """0 inside or on the edge, else the distance to the nearest edge."""
    if len(poly) < 3:
        return float("inf")
    if point_in_polygon(p, poly):
        return 0.0
    return min(_dist_to_segment(p, poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly)))


def zone_of(p: Point, zones: Zones, tolerance: float = ZONE_TOLERANCE) -> str | None:
    """Zone containing p (A–D order); else the nearest zone within `tolerance`, so a hand-drawn
    edge a little off doesn't lose people standing right next to it."""
    for key in ZONE_KEYS:
        if point_in_polygon(p, zones.get(key, [])):
            return key
    best = min(((distance_to_polygon(p, zones.get(k, [])), k) for k in ZONE_KEYS), default=(float("inf"), None))
    return best[1] if best[0] <= tolerance else None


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
