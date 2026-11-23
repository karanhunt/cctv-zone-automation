"""P10.4 — Build the Windows app: dist/ZoneControl/ZoneControl.exe (+ a .zip to copy to the PC).

    .venv\Scripts\python -m pip install pyinstaller
    .venv\Scripts\python build_exe.py

Needs yolov8n.onnx next to this file (make it once, see detector.py). PyTorch/ultralytics
are left out: the packaged app detects people with the ONNX model through OpenCV.
The build contains no keys or camera addresses — those go in ZoneControl\.env on the PC
(the app writes it in tabs 1 and 3).
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXCLUDE = ["torch", "torchvision", "ultralytics", "matplotlib", "pandas", "scipy", "polars",
           "IPython", "jupyter", "pytest", "onnx", "onnxruntime", "sympy", "PIL"]


def main() -> int:
    import PyInstaller.__main__

    onnx = HERE / "yolov8n.onnx"
    if not onnx.exists():
        print("yolov8n.onnx missing — export it first (see detector.py)", file=sys.stderr)
        return 1
    fw = HERE / "esp32"
    if not (fw / "firmware.bin").exists():
        print("vision/esp32 missing — run: python firmware/tools/build_generic.py", file=sys.stderr)
        return 1
    sep = ";" if sys.platform == "win32" else ":"
    args = ["app.py", "--name", "ZoneControl", "--noconfirm", "--clean", "--windowed",
            "--add-data", f"{onnx}{sep}.",
            "--add-data", f"{fw}{sep}esp32",  # generic ESP32 firmware (no keys inside)
            "--collect-submodules", "esptool", "--collect-data", "esptool",  # flasher + its stub files
            "--hidden-import", "main", "--hidden-import", "dotenv",
            "--distpath", str(HERE / "dist"), "--workpath", str(HERE / "build"), "--specpath", str(HERE / "build")]
    for m in EXCLUDE:
        args += ["--exclude-module", m]
    PyInstaller.__main__.run(args)
    out = HERE / "dist" / "ZoneControl"
    (out / "README.txt").write_text(
        "Zone Control — setup app for the classroom PC\r\n\r\n"
        "Double-click ZoneControl.exe and follow the steps on the left:\r\n"
        "1 Server - project URL, vision device key, ESP32 device key (once).\r\n"
        "2 Camera - CCTV recorder, IP camera or webcam; Save.\r\n"
        "3 Zones  - snapshot, draw the zones on the floor, Save zones.\r\n"
        "4 Relays - which relay (IN1-IN8) belongs to which zone; Save to server.\r\n"
        "5 ESP32  - plug the board in by USB: Install firmware, then send Wi-Fi + settings.\r\n"
        "6 Run    - Open live view to check, then Run in background + Start automatically.\r\n\r\n"
        "Settings are stored next to the .exe (.env, zones.json, zones_ref.npz, logs\). Keep this folder private.\r\n",
        encoding="utf-8")
    shutil.make_archive(str(HERE / "dist" / "ZoneControl"), "zip", out)
    print("built", out / "ZoneControl.exe")
    return 0


if __name__ == "__main__":
    sys.exit(main())
