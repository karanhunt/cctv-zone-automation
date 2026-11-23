"""P5.6 — vision-sync client (PRD §12, FR-V7).

Network errors are logged and the call returns None; the main loop retries on the
next tick and never crashes (CLAUDE.md). The device key and URL are never logged.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from automation import Assignment, Sensors, Settings, parse_assignment

log = logging.getLogger(__name__)

TIMEOUT_S = 5.0


class _Response(Protocol):
    status_code: int

    def json(self) -> Any: ...


class _Session(Protocol):
    def post(self, url: str, *, json: Any, headers: Mapping[str, str], timeout: float) -> _Response: ...


@dataclass(frozen=True)
class SyncResult:
    settings: Settings
    sensors: Sensors
    assignment: Assignment | None = None  # zone → relay assignment from the PC app (P10.1)
    snapshot_requested: bool = False       # someone pressed "Show camera" in the app (P11)


def build_body(
    camera_ok: bool,
    fps: float | None,
    zones: Mapping[str, Mapping[str, object]] | None,
    auto: Sequence[bool] | None,
    camera_moved: bool = False,
    snapshot_jpeg: str | None = None,
) -> dict[str, object]:
    """Request body. With the camera down (or zones/auto withheld) only health is sent,
    so the server keeps the last zones and auto_on (FR-V8)."""
    body: dict[str, object] = {"camera_ok": camera_ok, "fps": None if fps is None else round(fps, 2)}
    if camera_moved:
        body["camera_moved"] = True
    if snapshot_jpeg and camera_ok:
        body["snapshot_jpeg"] = snapshot_jpeg
    if camera_ok:
        if zones is None or auto is None:
            raise ValueError("zones and auto are required when camera_ok is true")
        body["zones"] = {k: dict(v) for k, v in zones.items()}
        body["auto"] = list(auto)
    return body


def parse_response(data: Any) -> SyncResult:
    if not isinstance(data, dict) or not isinstance(data.get("settings"), dict) \
            or not isinstance(data.get("sensors"), dict):
        raise ValueError("unexpected response shape")
    return SyncResult(Settings.from_dict(data["settings"]), Sensors.from_dict(data["sensors"]),
                      parse_assignment(data.get("relays")), data.get("snapshot_requested") is True)


class VisionCloud:
    def __init__(self, supabase_url: str, device_key: str, session: _Session | None = None,
                 timeout_s: float = TIMEOUT_S) -> None:
        if session is None:
            import requests  # lazy: tests inject a fake session

            session = requests.Session()
        self._url = supabase_url.rstrip("/") + "/functions/v1/vision-sync"
        self._headers = {"x-device-key": device_key, "content-type": "application/json"}
        self._session = session
        self._timeout = timeout_s

    def sync(
        self,
        camera_ok: bool,
        fps: float | None,
        zones: Mapping[str, Mapping[str, object]] | None = None,
        auto: Sequence[bool] | None = None,
        camera_moved: bool = False,
        snapshot_jpeg: str | None = None,
    ) -> SyncResult | None:
        body = build_body(camera_ok, fps, zones, auto, camera_moved, snapshot_jpeg)
        try:
            resp = self._session.post(self._url, json=body, headers=self._headers, timeout=self._timeout)
        except Exception as e:  # requests.RequestException and anything below it
            log.warning("vision-sync failed: %s", type(e).__name__)
            return None
        try:
            data = resp.json()
        except Exception:
            log.warning("vision-sync: HTTP %s with a non-JSON body", resp.status_code)
            return None
        if resp.status_code != 200:
            err = data.get("error", {}) if isinstance(data, dict) else {}
            log.warning("vision-sync: HTTP %s %s %s", resp.status_code, err.get("code"), err.get("message"))
            return None
        try:
            return parse_response(data)
        except (ValueError, TypeError) as e:
            log.warning("vision-sync: bad response (%s)", e)
            return None


class VisionConfigClient:
    """P10.1 — read/set the zone → relay assignment (Edge Function vision-config)."""

    def __init__(self, supabase_url: str, device_key: str, session: _Session | None = None,
                 timeout_s: float = 10.0) -> None:
        if session is None:
            import requests

            session = requests.Session()
        self._url = supabase_url.rstrip("/") + "/functions/v1/vision-config"
        self._headers = {"x-device-key": device_key, "content-type": "application/json"}
        self._session = session
        self._timeout = timeout_s

    def _call(self, body: dict[str, object]) -> dict[str, Any]:
        """Raises RuntimeError with a message for the user on any failure."""
        try:
            resp = self._session.post(self._url, json=body, headers=self._headers, timeout=self._timeout)
        except Exception as e:
            raise RuntimeError(f"can't reach the server ({type(e).__name__}) — check the internet") from None
        try:
            data = resp.json()
        except Exception:
            raise RuntimeError(f"server answered HTTP {resp.status_code}") from None
        if resp.status_code != 200:
            err = data.get("error", {}) if isinstance(data, dict) else {}
            if err.get("code") in ("INVALID_DEVICE_KEY", "MISSING_DEVICE_KEY"):
                raise RuntimeError("the device key is wrong — check VISION_DEVICE_KEY")
            raise RuntimeError(err.get("message") or f"server answered HTTP {resp.status_code}")
        relays = data.get("relays") if isinstance(data, dict) else None
        if not isinstance(relays, list):
            raise RuntimeError("unexpected answer from the server")
        return data

    def get(self) -> list[dict[str, object]]:
        return self._call({})["relays"]

    def overview(self) -> dict[str, Any]:
        """Relays plus status: seconds since the ESP32 / vision worker last checked in."""
        return self._call({})

    def set(self, relays: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
        return self._call({"relays": [dict(r) for r in relays]})["relays"]
