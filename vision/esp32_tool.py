"""P13 — Talk to the ESP32 over USB from the Windows app: find it, install the firmware,
send settings (server, device key, Wi-Fi) and read its status.

Settings protocol: one JSON line per command, the board answers one line "ZC> {...}"
(see firmware/lib/protocol/config_cmd.h). Opening the port never resets the board
(DTR/RTS are kept low).
"""

from __future__ import annotations

import io
import json
import re
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from contextlib import redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# USB-serial chips used on ESP32 boards (vendor id → name)
KNOWN_VIDS = {0x10C4: "CP210x", 0x1A86: "CH340/CH9102", 0x0403: "FTDI", 0x303A: "ESP32 USB"}
BAUD = 115200
ANSWER_PREFIX = "ZC> "


@dataclass(frozen=True)
class Board:
    port: str
    description: str


def find_boards(ports: Iterable[Any] | None = None) -> list[Board]:
    """USB ports that look like an ESP32 board (Bluetooth serial ports are skipped)."""
    if ports is None:
        from serial.tools import list_ports

        ports = list_ports.comports()
    out = []
    for p in ports:
        vid = getattr(p, "vid", None)
        desc = getattr(p, "description", "") or ""
        if vid in KNOWN_VIDS or re.search(r"CP210|CH34|CH910|USB.?SERIAL|UART", desc, re.I):
            out.append(Board(p.device, desc))
    return sorted(out, key=lambda b: b.port)


def parse_answer(line: str) -> dict[str, Any] | None:
    """'ZC> {...}' → dict; anything else (boot log lines) → None."""
    line = line.strip()
    if not line.startswith(ANSWER_PREFIX):
        return None
    try:
        data = json.loads(line[len(ANSWER_PREFIX):])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def settings_command(url: str = "", key: str = "", ssid: str = "", password: str = "",
                     ap_password: str = "") -> dict[str, str]:
    """{"cmd":"set", ...} with only the fields that were filled in. Raises ValueError."""
    cmd: dict[str, str] = {"cmd": "set"}
    url, key, ssid, ap_password = url.strip().rstrip("/"), key.strip(), ssid.strip(), ap_password.strip()
    if url:
        if not url.startswith("https://"):
            raise ValueError("the project URL starts with https://")
        cmd["url"] = url
    if key:
        if len(key) < 20:
            raise ValueError("the ESP32 device key looks too short")
        cmd["key"] = key
    if ssid:
        if len(ssid.encode()) > 32:
            raise ValueError("Wi-Fi name must be at most 32 characters")
        if password and not 8 <= len(password) <= 63:
            raise ValueError("Wi-Fi password must be 8-63 characters (or empty for an open network)")
        cmd["ssid"] = ssid
        cmd["pass"] = password
    elif password:
        raise ValueError("enter the Wi-Fi name too")
    if ap_password:
        if not 8 <= len(ap_password) <= 63:
            raise ValueError("setup-network password must be 8-63 characters")
        cmd["ap_pass"] = ap_password
    if len(cmd) == 1:
        raise ValueError("nothing to send")
    return cmd


def describe_status(info: Mapping[str, Any]) -> list[str]:
    """Plain-language lines for the status box."""
    wifi = info.get("wifi", {}) or {}
    srv = info.get("server", {}) or {}
    lines = [f"Firmware {info.get('fw', '?')} · MAC {info.get('mac', '?')}"]
    if wifi.get("connected"):
        lines.append(f"Wi-Fi: connected to {wifi.get('saved') or '?'} · {wifi.get('ip')} · {wifi.get('rssi')} dBm")
    elif wifi.get("saved"):
        lines.append(f"Wi-Fi: NOT connected (saved network: {wifi['saved']}). The ESP32 needs 2.4 GHz.")
    else:
        lines.append("Wi-Fi: no network saved yet")
    code = srv.get("last_http", 0)
    if not srv.get("url") or not srv.get("key_set"):
        lines.append("Server: not set — send the project URL and ESP32 key")
    elif code == 200:
        lines.append("Server: syncing OK")
    elif code == 401:
        lines.append("Server: the ESP32 key was rejected — check it")
    elif code == 0:
        lines.append("Server: waiting for the first sync")
    else:
        lines.append(f"Server: not reachable yet (last result {code})")
    lines.append(f"Setup network password (ZoneControl-Setup): {info.get('ap_password', '?')}")
    return lines


class Esp32Link:
    """One command at a time over the board's USB serial port."""

    def __init__(self, port: str, serial_factory: Callable[..., Any] | None = None) -> None:
        self.port = port
        self._factory = serial_factory

    def _open(self) -> Any:
        if self._factory is not None:
            return self._factory(self.port)
        import serial

        s = serial.Serial()
        s.port, s.baudrate, s.timeout = self.port, BAUD, 0.2
        s.dtr = False  # keep the board running (no reset / no download mode)
        s.rts = False
        s.open()
        return s

    def command(self, cmd: Mapping[str, Any], timeout_s: float = 4.0) -> dict[str, Any]:
        s = self._open()
        try:
            s.reset_input_buffer()
            s.write((json.dumps(cmd) + "\n").encode())
            end, buf = time.monotonic() + timeout_s, b""
            while time.monotonic() < end:
                buf += s.read(256)
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    ans = parse_answer(raw.decode("utf-8", "replace"))
                    if ans is not None:
                        return ans
        finally:
            s.close()
        raise RuntimeError("the ESP32 did not answer — is the Zone Control firmware installed?")

    def info(self) -> dict[str, Any]:
        return self.command({"cmd": "info"})

    def send_settings(self, cmd: Mapping[str, Any]) -> None:
        ans = self.command(cmd)
        if not ans.get("ok"):
            raise RuntimeError(f"the ESP32 refused: {ans.get('error', '?')}")

    def reboot(self) -> None:
        self.command({"cmd": "reboot"})


_PERCENT = re.compile(r"(\d{1,3})(?:\.\d+)? ?%")  # esptool 4 "(45 %)" and 5 "45.3%"


# Firmware parts and where they go in flash. Writing them separately keeps the NVS area
# (0x9000-0xDFFF: Wi-Fi, server URL, device key) — an update never wipes the settings.
PARTS = (("0x1000", "bootloader.bin"), ("0x8000", "partitions.bin"), ("0xe000", "boot_app0.bin"),
         ("0x10000", "firmware.bin"))


def flash(port: str, folder: Path, progress: Callable[[int], None] = lambda p: None) -> None:
    """Install the firmware parts from `folder` with esptool (keeps saved settings)."""
    import esptool

    class _Tee(io.TextIOBase):
        def __init__(self) -> None:
            self.text = ""

        def write(self, s: str) -> int:
            self.text += s
            for m in _PERCENT.finditer(s):
                progress(int(m.group(1)))
            return len(s)

    tee = _Tee()
    args = ["--chip", "esp32", "--port", port, "--baud", "460800", "write-flash", "-z"]
    for offset, name in PARTS:
        args += [offset, str(folder / name)]
    try:
        with redirect_stdout(tee):
            esptool.main(args)
    except SystemExit as e:  # esptool exits on errors
        if e.code not in (0, None):
            raise RuntimeError(_flash_error(tee.text)) from None
    except Exception as e:
        raise RuntimeError(_flash_error(tee.text + str(e))) from None
    progress(100)


def _flash_error(text: str) -> str:
    if re.search(r"could not open port|PermissionError|busy", text, re.I):
        return "the port is busy — close other programs using it (serial monitor, Arduino) or replug the board"
    if re.search(r"Failed to connect|No serial data", text, re.I):
        return "could not connect — hold the BOOT button, tap EN/RST, release BOOT, then try again"
    last = [ln for ln in text.splitlines() if ln.strip()][-1:] or ["unknown error"]
    return f"flashing failed: {last[0][:160]}"


def bundled_firmware() -> Path | None:
    """Folder with the generic firmware parts shipped with the app (no keys inside)."""
    here = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    for d in (here / "esp32", Path(__file__).resolve().parent / "esp32"):
        if all((d / name).exists() for _, name in PARTS):
            return d
    return None


def bundled_version(folder: Path) -> str:
    v = folder / "VERSION"
    return v.read_text(encoding="utf-8").strip() if v.exists() else "?"
