"""P10.4 — Pure helpers for the Windows setup app (app.py). No GUI, no I/O except the
small .env reader/writer, so everything here is unit-tested."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from urllib.parse import quote

from zones import ZONE_KEYS

# ---------------- recorder stream addresses ----------------

BRANDS = ("Hikvision / HiLook", "Dahua / CP Plus", "Other (type the address)")


def build_rtsp(brand: str, ip: str, port: int, user: str, password: str, channel: int,
               sub_stream: bool = True) -> str:
    """RTSP address of one camera on a recorder (NVR/DVR).

    Hikvision: /Streaming/Channels/<ch><01 main|02 sub>
    Dahua / CP Plus: /cam/realmonitor?channel=<ch>&subtype=<0 main|1 sub>
    """
    ip = ip.strip()
    if not ip:
        raise ValueError("enter the recorder's IP address")
    if not 1 <= int(port) <= 65535:
        raise ValueError("port must be 1-65535")
    if not 1 <= int(channel) <= 256:
        raise ValueError("channel must be 1-256")
    cred = ""
    if user:
        cred = quote(user, safe="") + (":" + quote(password, safe="") if password else "") + "@"
    base = f"rtsp://{cred}{ip}:{int(port)}"
    if brand.startswith("Hikvision"):
        return f"{base}/Streaming/Channels/{int(channel)}{'02' if sub_stream else '01'}"
    if brand.startswith("Dahua"):
        return f"{base}/cam/realmonitor?channel={int(channel)}&subtype={1 if sub_stream else 0}"
    raise ValueError("for other brands, type the full address")


def mask_url(url: str) -> str:
    """Hide the password in an rtsp://user:pass@host address (for showing on screen)."""
    if "://" not in url or "@" not in url:
        return url
    scheme, rest = url.split("://", 1)
    cred, host = rest.split("@", 1) if "@" in rest.split("/", 1)[0] else ("", rest)
    if not cred:
        return url
    user = cred.split(":", 1)[0]
    return f"{scheme}://{user}:****@{host}"


# ---------------- .env file ----------------

def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        out[k.strip()] = v
    return out


def write_env(path: Path, updates: Mapping[str, str]) -> None:
    """Set keys in .env, keeping comments, order and other keys."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    done: set[str] = set()
    out: list[str] = []
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in updates:
            out.append(f"{key}={updates[key]}")
            done.add(key)
        else:
            out.append(line)
    for k, v in updates.items():
        if k not in done:
            out.append(f"{k}={v}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


# ---------------- relay assignment table ----------------

NO_ZONE = "none"


def validate_relays(rows: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    """Rows from the relay table → body for vision-config. Raises ValueError with a message."""
    out = []
    for r in rows:
        ch = int(r["channel"])  # type: ignore[arg-type]
        name = str(r["name"]).strip()
        if not 1 <= len(name) <= 40:
            raise ValueError(f"relay {ch}: name must be 1-40 characters")
        kind = str(r["kind"])
        if kind not in ("fan", "light"):
            raise ValueError(f"relay {ch}: choose fan or light")
        zone = str(r["zone"])
        if zone != NO_ZONE and zone not in ZONE_KEYS:
            raise ValueError(f"relay {ch}: zone must be A-D or none")
        out.append({"channel": ch, "name": name, "kind": kind, "zone_key": None if zone == NO_ZONE else zone})
    return out


def zone_warnings(drawn: Mapping[str, Sequence[object]], rows: Sequence[Mapping[str, object]]) -> list[str]:
    """Friendly checks before saving: relays on undrawn zones, drawn zones with no relay."""
    used = {str(r["zone"]) for r in rows if str(r["zone"]) != NO_ZONE}
    have = {k for k, pts in drawn.items() if len(pts) >= 3}
    warnings = [f"Zone {z} has relays but is not drawn — they will never switch on automatically."
                for z in sorted(used - have)]
    warnings += [f"Zone {z} is drawn but no relay is assigned to it." for z in sorted(have - used)]
    return warnings


def startup_command(exe: Path, frozen: bool, python: Path | None = None, main_py: Path | None = None) -> str:
    """Line for the Windows Startup folder (.cmd) that starts the worker hidden."""
    if frozen:
        return f'start "" /min "{exe}" --worker'
    return f'start "" /min "{python}" "{main_py}"'


# ---------------- zone editor model (used by the Zones tab) ----------------

class ZoneEditorModel:
    """Polygons in normalised (0-1) coordinates, edited by clicks. No GUI."""

    def __init__(self, zones: Mapping[str, Sequence[tuple[float, float]]] | None = None) -> None:
        self.zones: dict[str, list[tuple[float, float]]] = {k: [] for k in ZONE_KEYS}
        for k, pts in (zones or {}).items():
            if k in self.zones:
                self.zones[k] = [(float(x), float(y)) for x, y in pts]
        self.current = "A"

    def nearest(self, x: float, y: float, radius: float) -> tuple[str, int] | None:
        """Corner within `radius` (normalised) of (x, y), current zone first."""
        order = [self.current] + [k for k in ZONE_KEYS if k != self.current]
        best: tuple[float, str, int] | None = None
        for k in order:
            for i, (px, py) in enumerate(self.zones[k]):
                d = ((px - x) ** 2 + (py - y) ** 2) ** 0.5
                if d <= radius and (best is None or d < best[0] - 1e-12):
                    best = (d, k, i)
            if best is not None and best[1] == self.current:
                break  # prefer the zone being edited
        return None if best is None else (best[1], best[2])

    @staticmethod
    def _clamp(v: float) -> float:
        return min(max(v, 0.0), 1.0)

    def add(self, x: float, y: float) -> None:
        self.zones[self.current].append((self._clamp(x), self._clamp(y)))

    def move(self, zone: str, index: int, x: float, y: float) -> None:
        self.zones[zone][index] = (self._clamp(x), self._clamp(y))

    def delete(self, zone: str, index: int) -> None:
        del self.zones[zone][index]

    def undo(self) -> None:
        if self.zones[self.current]:
            self.zones[self.current].pop()

    def clear(self) -> None:
        self.zones[self.current] = []

    def problems(self) -> list[str]:
        """Why the zones can't be saved yet (empty list = OK)."""
        out = [f"Zone {k} has only {len(p)} corner(s) — add at least 3 or clear it."
               for k, p in self.zones.items() if 0 < len(p) < 3]
        if not any(len(p) >= 3 for p in self.zones.values()):
            out.append("Draw at least one zone (3 or more corners).")
        return out

    def to_json(self) -> dict[str, list[list[float]]]:
        return {k: [[round(x, 4), round(y, 4)] for x, y in p] for k, p in self.zones.items() if len(p) >= 3}
