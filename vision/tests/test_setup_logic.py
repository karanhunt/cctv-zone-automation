"""P10.4 — setup app helpers."""

from pathlib import Path

import pytest

from setup_logic import (
    NO_ZONE, build_rtsp, mask_url, read_env, startup_command, validate_relays, write_env, zone_warnings,
)


def test_rtsp_hikvision_sub_and_main_stream():
    assert build_rtsp("Hikvision / HiLook", "192.168.1.64", 554, "viewer", "p@ss:1", 3) == \
        "rtsp://viewer:p%40ss%3A1@192.168.1.64:554/Streaming/Channels/302"
    assert build_rtsp("Hikvision / HiLook", "10.0.0.5", 554, "admin", "x", 1, sub_stream=False).endswith("/Channels/101")


def test_rtsp_dahua_cp_plus():
    assert build_rtsp("Dahua / CP Plus", "192.168.1.108", 554, "admin", "abc", 2) == \
        "rtsp://admin:abc@192.168.1.108:554/cam/realmonitor?channel=2&subtype=1"


def test_rtsp_errors():
    with pytest.raises(ValueError):
        build_rtsp("Hikvision / HiLook", "  ", 554, "a", "b", 1)
    with pytest.raises(ValueError):
        build_rtsp("Hikvision / HiLook", "1.2.3.4", 0, "a", "b", 1)
    with pytest.raises(ValueError):
        build_rtsp("Other (type the address)", "1.2.3.4", 554, "a", "b", 1)


def test_mask_url_hides_password_only():
    assert mask_url("rtsp://admin:secret@1.2.3.4:554/x") == "rtsp://admin:****@1.2.3.4:554/x"
    assert mask_url("rtsp://1.2.3.4/x") == "rtsp://1.2.3.4/x"
    assert mask_url("0") == "0"


def test_env_round_trip_keeps_other_lines(tmp_path: Path):
    p = tmp_path / ".env"
    p.write_text("# comment\nRTSP_URL=old\nSUPABASE_URL=https://x.supabase.co\n", encoding="utf-8")
    write_env(p, {"RTSP_URL": "rtsp://a:b@1.2.3.4/x", "VISION_DEVICE_KEY": "k"})
    text = p.read_text(encoding="utf-8")
    assert text.startswith("# comment\nRTSP_URL=rtsp://a:b@1.2.3.4/x\nSUPABASE_URL=")
    assert read_env(p) == {"RTSP_URL": "rtsp://a:b@1.2.3.4/x", "SUPABASE_URL": "https://x.supabase.co",
                           "VISION_DEVICE_KEY": "k"}


def test_read_env_missing_file_and_quotes(tmp_path: Path):
    assert read_env(tmp_path / "none") == {}
    p = tmp_path / ".env"
    p.write_text('A="quoted"\nB=\'single\'\n  # x=y\n', encoding="utf-8")
    assert read_env(p) == {"A": "quoted", "B": "single"}


ROWS = [{"channel": 1, "name": "Fan front", "kind": "fan", "zone": "A"},
        {"channel": 2, "name": "Spare", "kind": "light", "zone": NO_ZONE}]


def test_validate_relays_to_api_body():
    assert validate_relays(ROWS) == [
        {"channel": 1, "name": "Fan front", "kind": "fan", "zone_key": "A"},
        {"channel": 2, "name": "Spare", "kind": "light", "zone_key": None},
    ]
    with pytest.raises(ValueError, match="relay 1"):
        validate_relays([{**ROWS[0], "name": " "}])
    with pytest.raises(ValueError):
        validate_relays([{**ROWS[0], "zone": "E"}])


def test_zone_warnings():
    drawn = {"A": [(0, 0), (1, 0), (1, 1)], "B": [(0, 0), (1, 0), (1, 1)], "C": [], "D": []}
    rows = ROWS + [{"channel": 3, "name": "x", "kind": "fan", "zone": "C"}]
    w = zone_warnings(drawn, rows)
    assert any("Zone C has relays but is not drawn" in m for m in w)
    assert any("Zone B is drawn but no relay" in m for m in w)


def test_startup_command():
    assert startup_command(Path("C:/ZC/ZoneControl.exe"), True) == 'start "" /min "C:\\ZC\\ZoneControl.exe" --worker' \
        or startup_command(Path("C:/ZC/ZoneControl.exe"), True).endswith('ZoneControl.exe" --worker')


# ---- vision-config client ----

from cloud import VisionConfigClient  # noqa: E402


class Resp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


class Session:
    def __init__(self, resp=None, exc=None):
        self.resp, self.exc, self.sent = resp, exc, []

    def post(self, url, *, json, headers, timeout):
        self.sent.append((url, json, headers))
        if self.exc:
            raise self.exc
        return self.resp


def test_config_client_get_and_set():
    s = Session(Resp(200, {"relays": [{"channel": 1}]}))
    c = VisionConfigClient("https://x.supabase.co/", "KEY", s)
    assert c.get() == [{"channel": 1}]
    c.set([{"channel": 1, "name": "F", "kind": "fan", "zone_key": "A"}])
    assert s.sent[0][0] == "https://x.supabase.co/functions/v1/vision-config"
    assert s.sent[0][1] == {} and s.sent[1][1]["relays"][0]["zone_key"] == "A"
    assert s.sent[0][2]["x-device-key"] == "KEY"


def test_config_client_errors_are_friendly():
    with pytest.raises(RuntimeError, match="device key"):
        VisionConfigClient("u", "k", Session(Resp(401, {"error": {"code": "INVALID_DEVICE_KEY"}}))).get()
    with pytest.raises(RuntimeError, match="internet"):
        VisionConfigClient("u", "k", Session(exc=OSError("down"))).get()
    with pytest.raises(RuntimeError, match="name must"):
        VisionConfigClient("u", "k", Session(Resp(400, {"error": {"code": "INVALID_BODY", "message": "name must be 1-40"}}))).set([])


# ---- zone editor model ----

from setup_logic import ZoneEditorModel  # noqa: E402


def test_zone_editor_add_move_delete_undo_clear():
    m = ZoneEditorModel()
    for p in [(0.1, 0.5), (0.4, 0.5), (0.4, 0.9)]:
        m.add(*p)
    assert m.nearest(0.41, 0.51, 0.03) == ("A", 1)
    m.move("A", 1, 1.3, 0.55)                  # clamped to the frame
    assert m.zones["A"][1] == (1.0, 0.55)
    m.add(0.1, 0.9)
    m.delete("A", 3)
    assert len(m.zones["A"]) == 3
    m.undo()
    assert len(m.zones["A"]) == 2
    m.clear()
    assert m.zones["A"] == []


def test_zone_editor_prefers_current_zone_when_corners_touch():
    m = ZoneEditorModel({"A": [(0.5, 0.5), (0.6, 0.5), (0.6, 0.6)], "B": [(0.5, 0.5), (0.4, 0.5), (0.4, 0.6)]})
    m.current = "B"
    assert m.nearest(0.5, 0.5, 0.02) == ("B", 0)
    assert m.nearest(0.9, 0.9, 0.02) is None


def test_zone_editor_problems_and_json():
    m = ZoneEditorModel()
    assert m.problems() == ["Draw at least one zone (3 or more corners)."]
    m.add(0.1, 0.1); m.add(0.2, 0.1)
    assert "Zone A has only 2 corner(s)" in m.problems()[0]
    m.add(0.2, 0.2)
    m.current = "C"
    assert m.problems() == []
    assert m.to_json() == {"A": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2]]}
