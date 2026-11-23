"""Configuration from vision/.env (RTSP_URL, SUPABASE_URL, VISION_DEVICE_KEY).
Values are never printed or logged."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from zones import Zones, parse_zones

# Data folder (.env, zones.json, logs): next to the .exe when packaged (P10.4), else vision/.
HERE = (Path(sys.executable).resolve().parent if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parent)
ZONES_PATH = HERE / "zones.json"
ZONES_REF_PATH = HERE / "zones_ref.npz"  # alignment features (numbers only), P10.3


@dataclass(frozen=True)
class Config:
    rtsp_url: str | None
    supabase_url: str | None
    device_key: str | None


def load_config() -> Config:
    try:
        from dotenv import load_dotenv

        load_dotenv(HERE / ".env")
    except ImportError:
        pass
    return Config(
        rtsp_url=os.environ.get("RTSP_URL") or None,
        supabase_url=os.environ.get("SUPABASE_URL") or None,
        device_key=os.environ.get("VISION_DEVICE_KEY") or None,
    )


def video_source(cli_source: str | None, cfg: Config) -> str | int:
    """--source wins (a webcam index like '0' or a video file, handy for testing
    without the CCTV); otherwise RTSP_URL from .env."""
    src = cli_source or cfg.rtsp_url
    if not src:
        raise SystemExit("No video source: set RTSP_URL in vision/.env or pass --source")
    return int(src) if src.isdigit() else src


def load_zones(path: Path = ZONES_PATH) -> Zones:
    if not path.exists():
        raise SystemExit(f"{path.name} not found — draw the zones in the Zone Control app (step 3)")
    return parse_zones(json.loads(path.read_text(encoding="utf-8")))


def save_zones(zones: Zones, path: Path = ZONES_PATH) -> None:
    data = {k: [[round(x, 4), round(y, 4)] for x, y in poly] for k, poly in zones.items()}
    parse_zones(data)  # validate before writing
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
