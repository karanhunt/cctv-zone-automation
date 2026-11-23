"""P13 — Build the generic ESP32 firmware (no keys inside) for the Windows app.

    python -m platformio run -e esp32generic      (or let this script run it)
    python firmware/tools/build_generic.py

Copies bootloader/partitions/boot_app0/firmware into vision/esp32/ with a VERSION file;
build_exe.py bundles that folder. The app sends server URL, key and Wi-Fi over USB.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

FW = Path(__file__).resolve().parents[1]
OUT = FW.parent / "vision" / "esp32"
BUILD = FW / ".pio" / "build" / "esp32generic"


def main() -> int:
    subprocess.run([sys.executable, "-m", "platformio", "run", "-e", "esp32generic"], cwd=FW, check=True)
    boot_app0 = Path.home() / ".platformio/packages/framework-arduinoespressif32/tools/partitions/boot_app0.bin"
    OUT.mkdir(parents=True, exist_ok=True)
    for src, name in ((BUILD / "bootloader.bin", "bootloader.bin"), (BUILD / "partitions.bin", "partitions.bin"),
                      (boot_app0, "boot_app0.bin"), (BUILD / "firmware.bin", "firmware.bin")):
        shutil.copyfile(src, OUT / name)
    version = re.search(r'FIRMWARE_VERSION "([^"]+)"', (FW / "include/config.h").read_text(encoding="utf-8")).group(1)
    (OUT / "VERSION").write_text(version + "\n", encoding="utf-8")
    print(f"generic firmware {version} -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
