"""P6.1 — Automation rules (PRD §8.3–8.4, Appendix A.3). Pure logic, no I/O.

decide() returns auto[8] (index 0 = relay channel 1). Both rules use hysteresis
based on the previous auto state, so values hovering between the on/off
thresholds never make a relay chatter (T15).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields

# Default zone → (fan channel, light channel), PRD §7. Used until the server sends the
# assignment made in the PC setup app (P10.1).
ZONE_CHANNELS: dict[str, tuple[int, int]] = {"A": (1, 5), "B": (2, 6), "C": (3, 7), "D": (4, 8)}
CHANNELS = 8

# (channel, kind, zone or None) for each relay. zone None = the camera doesn't control it.
Assignment = tuple[tuple[int, str, str | None], ...]
DEFAULT_ASSIGNMENT: Assignment = tuple(sorted(
    [(fan, "fan", z) for z, (fan, _) in ZONE_CHANNELS.items()]
    + [(light, "light", z) for z, (_, light) in ZONE_CHANNELS.items()]))


def parse_assignment(rows: object) -> Assignment | None:
    """Relays list from vision-sync → Assignment; None if it is not usable."""
    if not isinstance(rows, list):
        return None
    out: list[tuple[int, str, str | None]] = []
    for r in rows:
        if not isinstance(r, dict):
            return None
        ch, kind, zone = r.get("channel"), r.get("kind"), r.get("zone_key")
        if not isinstance(ch, int) or not 1 <= ch <= CHANNELS or kind not in ("fan", "light"):
            return None
        if zone is not None and zone not in ZONE_CHANNELS:
            return None
        out.append((ch, kind, zone))
    if len({c for c, _, _ in out}) != len(out):
        return None
    return tuple(sorted(out))
SENSOR_MAX_AGE_S = 120


@dataclass(frozen=True)
class Settings:
    """Defaults from PRD §8.5. Updated from every vision-sync response."""

    automation_enabled: bool = True
    temp_on_c: float = 28.0
    temp_off_c: float = 26.0
    co2_on_ppm: float = 1000
    co2_off_ppm: float = 800
    light_on_below: float = 1200
    light_off_above: float = 1800
    occupied_confirm_s: float = 3
    vacant_off_s: float = 120

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Settings:
        """Build from the server's settings; unknown keys are ignored, missing keys keep defaults."""
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in names})  # type: ignore[arg-type]


@dataclass(frozen=True)
class Sensors:
    temperature_c: float | None = None
    co2_ppm: float | None = None
    ldr: float | None = None
    age_s: float | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> Sensors:
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in names})  # type: ignore[arg-type]

    def usable(self, max_age_s: float = SENSOR_MAX_AGE_S) -> Sensors:
        """Stale or unknown-age readings count as missing (PRD §12)."""
        if self.age_s is None or self.age_s > max_age_s:
            return Sensors()
        return self


def light_rule(occupied: bool, ldr: float | None, currently_on: bool, s: Settings) -> bool:
    if not occupied:
        return False
    if ldr is None:
        return True
    if currently_on:
        return not (ldr > s.light_off_above)
    return ldr < s.light_on_below


def fan_rule(
    occupied: bool, temp: float | None, co2: float | None, currently_on: bool, s: Settings
) -> bool:
    if not occupied:
        return False
    if temp is None and co2 is None:
        return True
    warm = (temp is not None and temp >= s.temp_on_c) or (co2 is not None and co2 >= s.co2_on_ppm)
    cool = (temp is None or temp <= s.temp_off_c) and (co2 is None or co2 <= s.co2_off_ppm)
    if currently_on:
        return not cool
    return warm


def decide(
    occupied: Mapping[str, bool],
    sensors: Sensors,
    settings: Settings,
    previous_auto: Sequence[bool],
    assignment: Assignment = DEFAULT_ASSIGNMENT,
) -> list[bool]:
    """auto[8] for the given occupancy, sensors and previous auto state.

    Each relay follows the fan or light rule of its zone; relays with no zone stay off.
    """
    if len(previous_auto) != CHANNELS:
        raise ValueError(f"previous_auto must have {CHANNELS} values")
    s = sensors.usable()
    auto = [False] * CHANNELS
    for ch, kind, zone in assignment:
        if zone is None:
            continue
        occ = occupied.get(zone, False)
        prev = previous_auto[ch - 1]
        if kind == "fan":
            auto[ch - 1] = fan_rule(occ, s.temperature_c, s.co2_ppm, prev, settings)
        else:
            auto[ch - 1] = light_rule(occ, s.ldr, prev, settings)
    return auto
