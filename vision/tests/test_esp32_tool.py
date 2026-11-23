"""P13 — ESP32 USB helper (no board needed)."""

from dataclasses import dataclass

import pytest

from esp32_tool import Board, Esp32Link, describe_status, find_boards, parse_answer, settings_command


@dataclass
class Port:
    device: str
    description: str
    vid: int | None = None


def test_find_boards_skips_bluetooth():
    ports = [Port("COM3", "Standard Serial over Bluetooth link (COM3)"),
             Port("COM5", "Silicon Labs CP210x USB to UART Bridge (COM5)", 0x10C4),
             Port("COM7", "USB-SERIAL CH340 (COM7)", 0x1A86)]
    assert find_boards(ports) == [Board("COM5", "Silicon Labs CP210x USB to UART Bridge (COM5)"),
                                  Board("COM7", "USB-SERIAL CH340 (COM7)")]


def test_parse_answer_ignores_log_lines():
    assert parse_answer("[wifi] connecting to Home") is None
    assert parse_answer('ZC> {"ok":true}') == {"ok": True}
    assert parse_answer("ZC> not json") is None


def test_settings_command_only_filled_fields():
    assert settings_command(ssid="Home", password="12345678") == {"cmd": "set", "ssid": "Home", "pass": "12345678"}
    c = settings_command(url="https://x.supabase.co/", key="k" * 43)
    assert c == {"cmd": "set", "url": "https://x.supabase.co", "key": "k" * 43}


@pytest.mark.parametrize("kw", [{}, {"url": "http://x"}, {"key": "short"}, {"ssid": "x", "password": "1234"},
                                {"password": "12345678"}, {"ap_password": "short"}, {"ssid": "x" * 33}])
def test_settings_command_errors(kw):
    with pytest.raises(ValueError):
        settings_command(**kw)


def test_describe_status_plain_words():
    info = {"fw": "1.1.0", "mac": "AA", "wifi": {"saved": "Home", "connected": True, "ip": "10.0.0.5", "rssi": -50},
            "server": {"url": "https://x", "key_set": True, "last_http": 200}, "ap_password": "zc-1"}
    lines = describe_status(info)
    assert "connected to Home" in lines[1] and lines[2] == "Server: syncing OK"
    info["server"]["last_http"] = 401
    assert "rejected" in describe_status(info)[2]
    info["wifi"]["connected"] = False
    assert "NOT connected" in describe_status(info)[1]


class FakeSerial:
    def __init__(self, lines):
        self.out = b"".join(l.encode() + b"\n" for l in lines)
        self.written = b""

    def reset_input_buffer(self):
        pass

    def write(self, b):
        self.written += b

    def read(self, n):
        chunk, self.out = self.out[:n], self.out[n:]
        return chunk

    def close(self):
        pass


def test_link_skips_boot_log_and_returns_answer():
    fake = FakeSerial(["[boot] firmware 1.1.0", 'ZC> {"ok":true,"fw":"1.1.0"}'])
    link = Esp32Link("COM5", lambda port: fake)
    assert link.info()["fw"] == "1.1.0"
    assert fake.written == b'{"cmd": "info"}\n'


def test_link_refusal_and_silence():
    link = Esp32Link("COM5", lambda port: FakeSerial(['ZC> {"ok":false,"error":"nothing to set"}']))
    with pytest.raises(RuntimeError, match="nothing to set"):
        link.send_settings({"cmd": "set"})
    with pytest.raises(RuntimeError, match="did not answer"):
        Esp32Link("COM5", lambda port: FakeSerial([])).command({"cmd": "info"}, timeout_s=0.3)
