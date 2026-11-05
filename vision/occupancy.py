"""P5.5 — Occupancy stabilisation per zone (PRD §8.2, Appendix A.2). Pure logic, no I/O.

- A zone becomes occupied after people are seen for `occupied_confirm_s`
  (gaps up to GAP_TOLERANCE_S don't reset the streak).
- It becomes vacant after nobody is seen for `vacant_off_s`.
- When the camera is down, don't call update() at all — the state stays frozen (FR-V8).

`now` is always passed in (seconds, monotonic) so tests can use a fake clock.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from zones import ZONE_KEYS

GAP_TOLERANCE_S = 2.0


@dataclass
class ZoneState:
    occupied: bool = False
    person_count: int = 0
    first_seen: float | None = None
    last_seen: float | None = None


class OccupancyTracker:
    def __init__(self) -> None:
        self.zones: dict[str, ZoneState] = {k: ZoneState() for k in ZONE_KEYS}

    def update(
        self,
        counts: Mapping[str, int],
        now: float,
        occupied_confirm_s: float,
        vacant_off_s: float,
    ) -> dict[str, ZoneState]:
        for key, z in self.zones.items():
            count = counts.get(key, 0)
            z.person_count = count

            if count > 0:
                z.last_seen = now
                if z.first_seen is None:
                    z.first_seen = now
            elif z.first_seen is not None and z.last_seen is not None and now - z.last_seen > GAP_TOLERANCE_S:
                z.first_seen = None  # streak broken

            # Measured to last_seen, not now: people must actually be seen at the end of the
            # confirm period. (Appendix A.2 used `now`, which let a 1.5 s appearance confirm.)
            if (
                not z.occupied
                and z.first_seen is not None
                and z.last_seen is not None
                and z.last_seen - z.first_seen >= occupied_confirm_s
            ):
                z.occupied = True
            if z.occupied and z.last_seen is not None and now - z.last_seen >= vacant_off_s:
                z.occupied = False
                z.first_seen = None
        return self.zones

    def resume(self, now: float) -> None:
        """Call when frames come back after a camera outage. The outage was missing
        data, not an empty room (rule 5): occupied zones restart their vacancy timer
        from now, and half-finished confirm streaks are dropped."""
        for z in self.zones.values():
            z.first_seen = None
            if z.occupied:
                z.last_seen = now

    def occupied(self) -> dict[str, bool]:
        return {k: z.occupied for k, z in self.zones.items()}

    def as_payload(self) -> dict[str, dict[str, object]]:
        """Zones in the vision-sync request shape (PRD §12)."""
        return {k: {"occupied": z.occupied, "person_count": z.person_count} for k, z in self.zones.items()}
