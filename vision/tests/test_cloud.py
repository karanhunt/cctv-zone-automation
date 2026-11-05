import logging

import pytest

from cloud import VisionCloud, build_body

ZONES = {k: {"occupied": k == "A", "person_count": 1 if k == "A" else 0} for k in "ABCD"}
AUTO = [True, False, False, False, True, False, False, False]
OK_RESPONSE = {
    "settings": {"automation_enabled": True, "temp_on_c": 28.0, "temp_off_c": 26.0,
                 "co2_on_ppm": 1000, "co2_off_ppm": 800, "light_on_below": 1200,
                 "light_off_above": 1800, "occupied_confirm_s": 3, "vacant_off_s": 90},
    "sensors": {"temperature_c": 29.5, "co2_ppm": 850, "ldr": 420, "age_s": 2},
}
KEY = "secret-device-key-123"


class FakeResponse:
    def __init__(self, status: int, body):
        self.status_code = status
        self._body = body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def post(self, url, *, json, headers, timeout):
        self.calls.append({"url": url, "json": json, "headers": headers, "timeout": timeout})
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def client(result) -> tuple[VisionCloud, FakeSession]:
    s = FakeSession(result)
    return VisionCloud("https://abc.supabase.co/", KEY, session=s), s


def test_body_with_camera_ok_matches_contract():
    assert build_body(True, 3.21456, ZONES, AUTO) == {
        "camera_ok": True, "fps": 3.21, "zones": ZONES, "auto": AUTO}


def test_body_with_camera_down_omits_zones_and_auto():
    assert build_body(False, 0.0, ZONES, AUTO) == {"camera_ok": False, "fps": 0.0}


def test_body_requires_zones_when_camera_ok():
    with pytest.raises(ValueError):
        build_body(True, 3.0, None, None)


def test_sync_success_returns_settings_and_sensors():
    c, s = client(FakeResponse(200, OK_RESPONSE))
    r = c.sync(True, 3.0, ZONES, AUTO)
    assert r is not None
    assert r.settings.vacant_off_s == 90
    assert r.sensors.temperature_c == 29.5 and r.sensors.age_s == 2
    call = s.calls[0]
    assert call["url"] == "https://abc.supabase.co/functions/v1/vision-sync"
    assert call["headers"]["x-device-key"] == KEY
    assert call["timeout"] == 5.0


@pytest.mark.parametrize("result", [
    ConnectionError("network down"),
    TimeoutError(),
    FakeResponse(401, {"error": {"code": "INVALID_DEVICE_KEY", "message": "unknown device key"}}),
    FakeResponse(500, ValueError("not json")),
    FakeResponse(200, {"unexpected": True}),
])
def test_sync_failures_return_none_and_never_raise(result):
    c, _ = client(result)
    assert c.sync(True, 3.0, ZONES, AUTO) is None


def test_errors_never_log_the_key_or_url(caplog):
    caplog.set_level(logging.DEBUG)
    c, _ = client(ConnectionError(f"failed https://abc.supabase.co key={KEY}"))
    c.sync(False, 0.0)
    c2, _ = client(FakeResponse(401, {"error": {"code": "INVALID_DEVICE_KEY", "message": "unknown"}}))
    c2.sync(False, 0.0)
    assert caplog.records
    assert KEY not in caplog.text
    assert "abc.supabase.co" not in caplog.text
