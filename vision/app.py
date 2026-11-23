"""P10.4 — Zone Control: Windows setup app for the vision PC.

    python app.py              # open the setup app
    python app.py --worker     # run the vision worker (what "Start" uses; also the packaged .exe)

Tabs: 1 Camera (recorder/webcam, preview) → 2 Zones (draw on a snapshot) →
3 Relays (which relay belongs to which zone, saved to Supabase) → 4 Run (live view,
background, start with Windows, log).

Video stays on this PC (rule 8): the snapshot is only kept in memory; zones_ref.npz
stores feature numbers, not an image.
"""

from __future__ import annotations

import base64
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from config import HERE, ZONES_PATH, ZONES_REF_PATH
from setup_logic import (
    BRANDS, NO_ZONE, ZoneEditorModel, build_rtsp, mask_url, read_env, startup_command, validate_relays,
    write_env, zone_warnings,
)
from zones import ZONE_KEYS

ENV_PATH = HERE / ".env"
FROZEN = getattr(sys, "frozen", False)
APP_TITLE = "Zone Control — setup"
ZONE_COLOURS = {"A": "#1f77b4", "B": "#2ca02c", "C": "#d62728", "D": "#9467bd"}
ZONE_BGR = {"A": (180, 119, 31), "B": (44, 160, 44), "C": (40, 39, 214), "D": (189, 103, 148)}
STARTUP_CMD = Path(os.environ.get("APPDATA", str(Path.home()))) / \
    "Microsoft/Windows/Start Menu/Programs/Startup/ZoneControl worker.cmd"


def to_photo(image: Any, max_w: int, max_h: int) -> tuple[tk.PhotoImage, float]:
    """OpenCV BGR image → Tk PhotoImage fitted into max_w×max_h (no Pillow needed)."""
    import cv2

    h, w = image.shape[:2]
    scale = min(max_w / w, max_h / h, 1.0)
    if scale != 1.0:
        image = cv2.resize(image, (max(1, int(w * scale)), max(1, int(h * scale))))
    ok, png = cv2.imencode(".png", image)
    return tk.PhotoImage(data=base64.b64encode(png.tobytes())), scale


class Grabber:
    """Reads a source in a thread and keeps only the latest frame (for preview/snapshot)."""

    def __init__(self) -> None:
        self.frame: Any = None
        self.error = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._cap: Any = None

    def start(self, source: str | int) -> None:
        self.stop()
        self.frame, self.error = None, ""
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(source,), daemon=True)
        self._thread.start()

    def _run(self, source: str | int) -> None:
        from camera import open_capture

        try:
            import cv2

            self._cap = open_capture(source)
            if not self._cap.isOpened():
                self.error = "could not open the camera / address"
                return
            is_file = isinstance(source, str) and os.path.isfile(source)
            period = 1.0 / max(1.0, min(self._cap.get(cv2.CAP_PROP_FPS) or 10.0, 60.0)) if is_file else 0.0
            fails = 0
            while not self._stop.is_set():
                ok, img = self._cap.read()
                if not ok and is_file:
                    self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)  # loop a video file
                    ok, img = self._cap.read()
                if ok and img is not None:
                    self.frame, fails = img, 0
                    if period:
                        self._stop.wait(period)
                else:
                    fails += 1
                    if fails > 50:
                        self.error = "no picture from the camera"
                        return
                    time.sleep(0.1)
        except Exception as e:  # never crash the GUI
            self.error = f"{type(e).__name__}"
        finally:
            if self._cap is not None:
                self._cap.release()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None


def source_from_env() -> str | int | None:
    v = read_env(ENV_PATH).get("RTSP_URL", "").strip()
    if not v:
        return None
    return int(v) if v.isdigit() else v


def worker_command(debug: bool) -> list[str]:
    if FROZEN:
        cmd = [sys.executable, "--worker"]
    else:
        cmd = [sys.executable, str(Path(__file__).resolve().parent / "main.py")]
    return cmd + (["--debug"] if debug else [])


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1180x780")
        self.minsize(980, 640)
        self.grabber = Grabber()
        self.snapshot: Any = None
        self.worker: subprocess.Popen | None = None
        self._preview_photo: tk.PhotoImage | None = None
        self._zone_photo: tk.PhotoImage | None = None
        self._zone_scale = 1.0
        self._zone_offset = (0, 0)
        self._drag: tuple[str, int] | None = None
        self._people: list[dict[str, float]] = []
        self._detector: Any = None
        self._relays_loaded = False
        self._ui: queue.Queue = queue.Queue()  # results from background threads → GUI thread

        try:
            import json

            from zones import parse_zones
            existing = parse_zones(json.loads(ZONES_PATH.read_text(encoding="utf-8"))) if ZONES_PATH.exists() else {}
        except Exception:
            existing = {}
        self.model = ZoneEditorModel(existing)

        style = ttk.Style(self)
        style.configure("Hint.TLabel", foreground="#555")
        style.configure("Big.TButton", padding=(10, 6))

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self.nb = nb
        self._build_camera(ttk.Frame(nb, padding=10))
        self._build_zones(ttk.Frame(nb, padding=10))
        self._build_relays(ttk.Frame(nb, padding=10))
        self._build_run(ttk.Frame(nb, padding=10))
        nb.bind("<<NotebookTabChanged>>", self._on_tab)

        self.status = tk.StringVar(value="Step 1: connect the camera.")
        ttk.Label(self, textvariable=self.status, anchor="w").pack(fill="x", padx=12, pady=(0, 8))
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(100, self._tick)

        src = source_from_env()
        if src is not None:
            self.status.set("Camera from settings: connecting…")
            self.grabber.start(src)

    # ------------------------------------------------------------ 1 Camera
    def _build_camera(self, f: ttk.Frame) -> None:
        self.nb.add(f, text="  1  Camera  ")
        left = ttk.Frame(f)
        left.pack(side="left", fill="y", padx=(0, 12))
        env = read_env(ENV_PATH)
        self.src_kind = tk.StringVar(value="recorder")
        cur = env.get("RTSP_URL", "")
        if cur.isdigit():
            self.src_kind.set("webcam")
        elif cur:
            self.src_kind.set("address")

        ttk.Label(left, text="Where is the video?", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        for value, text in (("recorder", "CCTV recorder (NVR/DVR) or IP camera"),
                            ("webcam", "USB webcam on this PC"),
                            ("address", "Full RTSP address or a video file")):
            ttk.Radiobutton(left, text=text, value=value, variable=self.src_kind,
                            command=self._show_src_fields).pack(anchor="w", pady=1)

        self.rec_box = ttk.LabelFrame(left, text="Recorder", padding=8)
        self.brand = tk.StringVar(value=BRANDS[0])
        self.ip = tk.StringVar()
        self.port = tk.StringVar(value="554")
        self.user = tk.StringVar(value="admin")
        self.pwd = tk.StringVar()
        self.channel = tk.StringVar(value="1")
        self.sub = tk.BooleanVar(value=True)
        rows = [("Brand", ttk.Combobox(self.rec_box, textvariable=self.brand, values=BRANDS[:2], state="readonly", width=24)),
                ("IP address", ttk.Entry(self.rec_box, textvariable=self.ip, width=26)),
                ("RTSP port", ttk.Entry(self.rec_box, textvariable=self.port, width=8)),
                ("Username", ttk.Entry(self.rec_box, textvariable=self.user, width=26)),
                ("Password", ttk.Entry(self.rec_box, textvariable=self.pwd, show="•", width=26)),
                ("Camera / channel no.", ttk.Spinbox(self.rec_box, from_=1, to=64, textvariable=self.channel, width=6))]
        for r, (label, w) in enumerate(rows):
            ttk.Label(self.rec_box, text=label).grid(row=r, column=0, sticky="w", pady=2)
            w.grid(row=r, column=1, sticky="w", pady=2)
        ttk.Checkbutton(self.rec_box, text="Sub-stream (recommended: lighter, enough for people)",
                        variable=self.sub).grid(row=len(rows), column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Label(self.rec_box, text="Tip: find the IP with Hikvision SADP / Dahua ConfigTool,\n"
                  "or in the recorder's Network menu. Use a view-only user.",
                  style="Hint.TLabel").grid(row=len(rows) + 1, column=0, columnspan=2, sticky="w", pady=(6, 0))

        self.cam_box = ttk.LabelFrame(left, text="Webcam", padding=8)
        self.cam_index = tk.StringVar(value=cur if cur.isdigit() else "0")
        ttk.Label(self.cam_box, text="Camera number").grid(row=0, column=0, sticky="w")
        ttk.Spinbox(self.cam_box, from_=0, to=9, textvariable=self.cam_index, width=5).grid(row=0, column=1, padx=6)

        self.addr_box = ttk.LabelFrame(left, text="Address or file", padding=8)
        self.addr = tk.StringVar(value=cur if cur and not cur.isdigit() else "")
        ttk.Entry(self.addr_box, textvariable=self.addr, width=34, show="").grid(row=0, column=0, sticky="we")
        ttk.Button(self.addr_box, text="Browse…", command=self._browse).grid(row=1, column=0, sticky="w", pady=4)

        btns = ttk.Frame(left)
        self.src_btns = btns
        ttk.Button(btns, text="Connect / preview", style="Big.TButton", command=self._connect).pack(fill="x", pady=2)
        ttk.Button(btns, text="Save as the camera for this room", style="Big.TButton",
                   command=self._save_source).pack(fill="x", pady=2)
        self.saved_src = tk.StringVar(value=f"Saved: {mask_url(cur)}" if cur else "Saved: nothing yet")
        ttk.Label(btns, textvariable=self.saved_src, style="Hint.TLabel", wraplength=300).pack(anchor="w", pady=4)

        self.preview = tk.Canvas(f, bg="#222", highlightthickness=0)
        self.preview.pack(side="left", fill="both", expand=True)
        self.preview_msg = self.preview.create_text(20, 20, anchor="nw", fill="#ddd", text="No picture yet.")
        self._show_src_fields()

    def _show_src_fields(self) -> None:
        for box in (self.rec_box, self.cam_box, self.addr_box, self.src_btns):
            box.pack_forget()
        box = {"recorder": self.rec_box, "webcam": self.cam_box, "address": self.addr_box}[self.src_kind.get()]
        box.pack(fill="x", pady=8)
        self.src_btns.pack(fill="x")

    def _browse(self) -> None:
        p = filedialog.askopenfilename(filetypes=[("Video", "*.mp4 *.avi *.mkv *.mov"), ("All", "*.*")])
        if p:
            self.addr.set(p)

    def _source(self) -> str | int:
        kind = self.src_kind.get()
        if kind == "webcam":
            return int(self.cam_index.get())
        if kind == "address":
            v = self.addr.get().strip()
            if not v:
                raise ValueError("type an address or choose a file")
            return v
        return build_rtsp(self.brand.get(), self.ip.get(), int(self.port.get() or 554), self.user.get(),
                          self.pwd.get(), int(self.channel.get() or 1), self.sub.get())

    def _connect(self) -> None:
        try:
            src = self._source()
        except ValueError as e:
            messagebox.showerror(APP_TITLE, str(e))
            return
        if self._worker_running() and isinstance(src, int):
            messagebox.showinfo(APP_TITLE, "Stop the running worker first (tab 4): a webcam can only be used by one program.")
            return
        self.status.set(f"Connecting to {mask_url(str(src))} …")
        self.grabber.start(src)

    def _save_source(self) -> None:
        try:
            src = self._source()
        except ValueError as e:
            messagebox.showerror(APP_TITLE, str(e))
            return
        write_env(ENV_PATH, {"RTSP_URL": str(src)})
        self.saved_src.set(f"Saved: {mask_url(str(src))}")
        self.status.set("Camera saved. Step 2: draw the zones.")

    # ------------------------------------------------------------ 2 Zones
    def _build_zones(self, f: ttk.Frame) -> None:
        self.nb.add(f, text="  2  Zones  ")
        side = ttk.Frame(f)
        side.pack(side="left", fill="y", padx=(0, 12))
        ttk.Label(side, text="Draw the zones", font=("Segoe UI", 11, "bold")).pack(anchor="w")
        ttk.Label(side, style="Hint.TLabel", wraplength=260, justify="left", text=(
            "Pick a zone, then click its corners on the picture (as many as you like). "
            "Drag a corner to move it, right-click a corner to delete it.\n\n"
            "Draw on the FLOOR / chair legs: a person counts where their feet are "
            "(bottom-middle of their box). Leave a zone empty if the room needs fewer.")).pack(anchor="w", pady=(2, 8))
        self.zone_var = tk.StringVar(value="A")
        for k in ZONE_KEYS:
            row = ttk.Frame(side)
            row.pack(anchor="w", pady=1)
            tk.Label(row, width=2, bg=ZONE_COLOURS[k]).pack(side="left", padx=(0, 6))
            ttk.Radiobutton(row, text=f"Zone {k}", value=k, variable=self.zone_var,
                            command=lambda: self._set_zone()).pack(side="left")
        for text, cmd in (("Undo last corner", self._undo), ("Clear this zone", self._clear_zone),
                          ("New snapshot from camera", self._take_snapshot),
                          ("Test: find people now", self._test_detect),
                          ("Save zones", self._save_zones)):
            ttk.Button(side, text=text, command=cmd, style="Big.TButton").pack(fill="x", pady=3)
        self.keep_aligned = tk.BooleanVar(value=ZONES_REF_PATH.exists() or not ZONES_PATH.exists())
        ttk.Checkbutton(side, variable=self.keep_aligned, command=self._toggle_alignment,
                        text="Keep zones in place if the camera\nis nudged (fixed CCTV). Turn off for\na webcam that gets moved.").pack(anchor="w", pady=(8, 0))
        self.zone_info = tk.StringVar()
        ttk.Label(side, textvariable=self.zone_info, wraplength=260, justify="left").pack(anchor="w", pady=8)

        self.canvas = tk.Canvas(f, bg="#222", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", lambda e: setattr(self, "_drag", None))
        self.canvas.bind("<Button-3>", self._right_click)
        self.canvas.bind("<Configure>", lambda e: self._draw_zones())

    def _set_zone(self) -> None:
        self.model.current = self.zone_var.get()
        self._draw_zones()

    def _take_snapshot(self) -> None:
        if self.grabber.frame is None:
            messagebox.showinfo(APP_TITLE, "No picture yet — connect the camera in tab 1 first.")
            return
        self.snapshot = self.grabber.frame.copy()
        self._people = []
        self._draw_zones()
        self.status.set("Snapshot taken. Click the corners of each zone.")

    def _to_norm(self, x: int, y: int) -> tuple[float, float] | None:
        if self.snapshot is None:
            return None
        h, w = self.snapshot.shape[:2]
        ox, oy = self._zone_offset
        nx, ny = (x - ox) / (w * self._zone_scale), (y - oy) / (h * self._zone_scale)
        return (nx, ny) if -0.02 <= nx <= 1.02 and -0.02 <= ny <= 1.02 else None

    def _radius(self) -> float:
        return 10 / (self.snapshot.shape[1] * self._zone_scale) if self.snapshot is not None else 0.02

    def _click(self, e: tk.Event) -> None:
        p = self._to_norm(e.x, e.y)
        if p is None:
            return
        hit = self.model.nearest(*p, self._radius())
        if hit:
            self._drag = hit
        else:
            self.model.add(*p)
        self._draw_zones()

    def _drag_move(self, e: tk.Event) -> None:
        if self._drag is None:
            return
        p = self._to_norm(e.x, e.y)
        if p:
            self.model.move(*self._drag, *p)
            self._draw_zones()

    def _right_click(self, e: tk.Event) -> None:
        p = self._to_norm(e.x, e.y)
        hit = self.model.nearest(*p, self._radius()) if p else None
        if hit:
            self.model.delete(*hit)
            self._draw_zones()

    def _undo(self) -> None:
        self.model.undo()
        self._draw_zones()

    def _clear_zone(self) -> None:
        self.model.clear()
        self._draw_zones()

    def _draw_zones(self) -> None:
        c = self.canvas
        c.delete("all")
        if self.snapshot is None:
            c.create_text(20, 20, anchor="nw", fill="#ddd",
                          text="No snapshot. Connect the camera (tab 1), then press 'New snapshot from camera'.")
            return
        import cv2

        img = self.snapshot.copy()
        h, w = img.shape[:2]
        for p in self._people:  # test detections
            cv2.rectangle(img, (int(p["x1"]), int(p["y1"])), (int(p["x2"]), int(p["y2"])), (0, 220, 255), 2)
            cv2.circle(img, (int((p["x1"] + p["x2"]) / 2), int(p["y2"])), 5, (0, 0, 255), -1)
        cw, ch = max(c.winfo_width(), 200), max(c.winfo_height(), 200)
        self._zone_photo, self._zone_scale = to_photo(img, cw, ch)
        ox, oy = (cw - int(w * self._zone_scale)) // 2, (ch - int(h * self._zone_scale)) // 2
        self._zone_offset = (ox, oy)
        c.create_image(ox, oy, anchor="nw", image=self._zone_photo)
        s = self._zone_scale
        for k, pts in self.model.zones.items():
            if not pts:
                continue
            xy = [(ox + x * w * s, oy + y * h * s) for x, y in pts]
            width = 3 if k == self.model.current else 2
            if len(xy) >= 3:
                c.create_polygon(*[v for p in xy for v in p], outline=ZONE_COLOURS[k], fill="", width=width)
            elif len(xy) == 2:
                c.create_line(*[v for p in xy for v in p], fill=ZONE_COLOURS[k], width=width)
            for x, y in xy:
                c.create_oval(x - 5, y - 5, x + 5, y + 5, fill=ZONE_COLOURS[k], outline="white")
            cx, cy = sum(x for x, _ in xy) / len(xy), sum(y for _, y in xy) / len(xy)
            c.create_text(cx, cy, text=k, fill="white", font=("Segoe UI", 16, "bold"))
        n = {k: len(v) for k, v in self.model.zones.items()}
        self.zone_info.set("Corners: " + ", ".join(f"{k} {v}" for k, v in n.items()))

    def _toggle_alignment(self) -> None:
        if not self.keep_aligned.get():
            ZONES_REF_PATH.unlink(missing_ok=True)
            self.status.set("Shift correction off. Restart the worker (tab 4) to apply.")
        else:
            self.status.set("Shift correction will be on after you press 'Save zones'.")

    def _test_detect(self) -> None:
        if self.snapshot is None:
            messagebox.showinfo(APP_TITLE, "Take a snapshot first.")
            return
        self.status.set("Finding people… (first time loads the model, a few seconds)")
        snap = self.snapshot.copy()

        def work() -> None:
            try:
                if self._detector is None:
                    from detector import Detector
                    self._detector = Detector()
                people = self._detector.detect(snap)
            except Exception as e:
                msg = f"Detection failed: {e}"
                self._ui.put(lambda: messagebox.showerror(APP_TITLE, msg))
                return
            self._ui.put(lambda: self._show_detect(people))

        threading.Thread(target=work, daemon=True).start()

    def _show_detect(self, people: list[dict[str, float]]) -> None:
        from zones import count_people, parse_zones

        self._people = people
        self._draw_zones()
        h, w = self.snapshot.shape[:2]
        try:
            counts = count_people(people, w, h, parse_zones(self.model.to_json()))
            per = ", ".join(f"{k}: {v}" for k, v in counts.items() if self.model.zones[k])
        except ValueError:
            per = "draw zones to see counts"
        self.status.set(f"Found {len(people)} people. Per zone: {per}")

    def _save_zones(self) -> None:
        probs = self.model.problems()
        if probs:
            messagebox.showerror(APP_TITLE, "\n".join(probs))
            return
        if self.snapshot is None:
            messagebox.showerror(APP_TITLE, "Take a snapshot first (it is used to keep the zones in place).")
            return
        from align import features
        from config import save_zones
        from zones import parse_zones

        save_zones(parse_zones(self.model.to_json()))
        ref = features(self.snapshot, self._people) if self.keep_aligned.get() else None  # people masked out
        if not self.keep_aligned.get():
            ZONES_REF_PATH.unlink(missing_ok=True)
            note = "Shift correction is off."
        elif ref is not None:
            ref.save(ZONES_REF_PATH)
            note = "Shift correction is on (reference features saved, no picture)."
        else:
            ZONES_REF_PATH.unlink(missing_ok=True)
            note = "The picture has too little detail for shift correction; it is off."
        self.status.set("Zones saved. Step 3: assign the relays. " + note)
        if self._worker_running():
            messagebox.showinfo(APP_TITLE, "Restart the worker (tab 4) to use the new zones.")

    # ------------------------------------------------------------ 3 Relays
    def _build_relays(self, f: ttk.Frame) -> None:
        self.nb.add(f, text="  3  Relays  ")
        env = read_env(ENV_PATH)
        srv = ttk.LabelFrame(f, text="Server (Supabase)", padding=8)
        srv.pack(fill="x")
        self.sb_url = tk.StringVar(value=env.get("SUPABASE_URL", ""))
        self.sb_key = tk.StringVar(value=env.get("VISION_DEVICE_KEY", ""))
        ttk.Label(srv, text="Project URL").grid(row=0, column=0, sticky="w")
        ttk.Entry(srv, textvariable=self.sb_url, width=50).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Label(srv, text="Vision device key").grid(row=1, column=0, sticky="w")
        ttk.Entry(srv, textvariable=self.sb_key, width=50, show="•").grid(row=1, column=1, sticky="w", padx=6)
        ttk.Button(srv, text="Save connection", command=self._save_server).grid(row=0, column=2, rowspan=2, padx=6)

        ttk.Label(f, text="Which relay belongs to which zone", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(12, 2))
        ttk.Label(f, style="Hint.TLabel", text="Relay number = the channel on the relay board (IN1–IN8). "
                  "Several relays can share a zone. 'none' = the camera never switches it.").pack(anchor="w")
        table = ttk.Frame(f, padding=(0, 8))
        table.pack(anchor="w")
        for c, h in enumerate(("Relay", "Name (shown in the app)", "Type", "Zone")):
            ttk.Label(table, text=h, font=("Segoe UI", 9, "bold")).grid(row=0, column=c, sticky="w", padx=4)
        self.rows: list[dict[str, Any]] = []
        defaults = [(f"Fan {i}", "fan", "ABCD"[i - 1]) for i in range(1, 5)] + \
                   [(f"Light {i}", "light", "ABCD"[i - 1]) for i in range(1, 5)]
        for i, (name, kind, zone) in enumerate(defaults, start=1):
            row = {"channel": i, "name": tk.StringVar(value=name), "kind": tk.StringVar(value=kind),
                   "zone": tk.StringVar(value=zone)}
            ttk.Label(table, text=f"IN{i}").grid(row=i, column=0, padx=4, pady=2)
            ttk.Entry(table, textvariable=row["name"], width=28).grid(row=i, column=1, padx=4)
            ttk.Combobox(table, textvariable=row["kind"], values=("fan", "light"), state="readonly",
                         width=8).grid(row=i, column=2, padx=4)
            ttk.Combobox(table, textvariable=row["zone"], values=(*ZONE_KEYS, NO_ZONE), state="readonly",
                         width=8).grid(row=i, column=3, padx=4)
            self.rows.append(row)
        btns = ttk.Frame(f)
        btns.pack(anchor="w", pady=6)
        ttk.Button(btns, text="Load from server", command=self._load_relays).pack(side="left", padx=(0, 6))
        ttk.Button(btns, text="Save to server", style="Big.TButton", command=self._save_relays).pack(side="left")

    def _save_server(self) -> None:
        url, key = self.sb_url.get().strip().rstrip("/"), self.sb_key.get().strip()
        if not url.startswith("https://"):
            messagebox.showerror(APP_TITLE, "The project URL starts with https://")
            return
        write_env(ENV_PATH, {"SUPABASE_URL": url, "VISION_DEVICE_KEY": key})
        self.status.set("Server connection saved.")

    def _client(self):
        from cloud import VisionConfigClient

        url, key = self.sb_url.get().strip(), self.sb_key.get().strip()
        if not url or not key:
            raise RuntimeError("enter the project URL and the vision device key first")
        return VisionConfigClient(url, key)

    def _row_values(self) -> list[dict[str, object]]:
        return [{"channel": r["channel"], "name": r["name"].get(), "kind": r["kind"].get(), "zone": r["zone"].get()}
                for r in self.rows]

    def _load_relays(self) -> None:
        try:
            client = self._client()  # read the fields here: Tk variables only on the GUI thread
        except RuntimeError as e:
            messagebox.showerror(APP_TITLE, str(e))
            return
        self._in_thread(client.get, self._fill_relays, "Loading relays…")

    def _fill_relays(self, relays: list[dict[str, object]]) -> None:
        for r in relays:
            ch = int(r["channel"])  # type: ignore[arg-type]
            if 1 <= ch <= 8:
                row = self.rows[ch - 1]
                row["name"].set(str(r["name"]))
                row["kind"].set(str(r["kind"]))
                row["zone"].set(str(r["zone_key"]) if r["zone_key"] else NO_ZONE)
        self.status.set("Relays loaded from the server.")

    def _save_relays(self) -> None:
        try:
            body = validate_relays(self._row_values())
        except ValueError as e:
            messagebox.showerror(APP_TITLE, str(e))
            return
        warns = zone_warnings(self.model.zones, self._row_values())
        if warns and not messagebox.askyesno(APP_TITLE, "\n".join(warns) + "\n\nSave anyway?"):
            return
        try:
            client = self._client()
        except RuntimeError as e:
            messagebox.showerror(APP_TITLE, str(e))
            return
        self._in_thread(lambda: client.set(body), lambda r: (self._fill_relays(r), self.status.set(
            "Saved. The worker uses the new assignment within a few seconds. Step 4: run it.")), "Saving…")

    def _in_thread(self, job, done, msg: str) -> None:
        self.status.set(msg)

        def run() -> None:
            try:
                result = job()
            except Exception as e:
                msg = str(e)
                self._ui.put(lambda: (messagebox.showerror(APP_TITLE, msg), self.status.set(msg)))
                return
            self._ui.put(lambda: done(result))

        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------ 4 Run
    def _build_run(self, f: ttk.Frame) -> None:
        self.nb.add(f, text="  4  Run  ")
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Button(top, text="Open live view (check it works)", style="Big.TButton",
                   command=lambda: self._start_worker(True)).pack(side="left", padx=(0, 6))
        ttk.Button(top, text="Run in background", style="Big.TButton",
                   command=lambda: self._start_worker(False)).pack(side="left", padx=6)
        ttk.Button(top, text="Stop", style="Big.TButton", command=self._stop_worker).pack(side="left", padx=6)
        self.autostart = tk.BooleanVar(value=STARTUP_CMD.exists())
        ttk.Checkbutton(top, text="Start automatically when Windows starts", variable=self.autostart,
                        command=self._toggle_autostart).pack(side="left", padx=18)
        self.run_state = tk.StringVar(value="Worker: not running")
        ttk.Label(f, textvariable=self.run_state, font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(10, 2))
        ttk.Label(f, style="Hint.TLabel", text="Live view: a window with the camera, zones and detected people "
                  "(press q in it to close). The log below updates every few seconds.").pack(anchor="w")
        self.log = tk.Text(f, height=24, wrap="none", font=("Consolas", 9), bg="#111", fg="#ddd")
        self.log.pack(fill="both", expand=True, pady=6)

    def _worker_running(self) -> bool:
        return self.worker is not None and self.worker.poll() is None

    def _start_worker(self, debug: bool) -> None:
        if self._worker_running():
            messagebox.showinfo(APP_TITLE, "The worker is already running. Press Stop first.")
            return
        if not ZONES_PATH.exists():
            messagebox.showerror(APP_TITLE, "Save the zones first (tab 2).")
            return
        env = read_env(ENV_PATH)
        if not env.get("RTSP_URL") or not env.get("SUPABASE_URL") or not env.get("VISION_DEVICE_KEY"):
            messagebox.showerror(APP_TITLE, "Save the camera (tab 1) and the server connection (tab 3) first.")
            return
        if str(env["RTSP_URL"]).isdigit():
            self.grabber.stop()  # a webcam can only be opened by one program
        flags = 0 if debug else getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.worker = subprocess.Popen(worker_command(debug), cwd=str(HERE), creationflags=flags,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.status.set("Worker started" + (" with live view." if debug else " in the background."))

    def _stop_worker(self) -> None:
        if self._worker_running():
            self.worker.terminate()
            try:
                self.worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.worker.kill()
        self.status.set("Worker stopped.")

    def _toggle_autostart(self) -> None:
        if self.autostart.get():
            line = startup_command(Path(sys.executable), FROZEN, Path(sys.executable).with_name("pythonw.exe")
                                   if not FROZEN else None, Path(__file__).resolve().parent / "main.py")
            STARTUP_CMD.parent.mkdir(parents=True, exist_ok=True)
            STARTUP_CMD.write_text(f'@echo off\ncd /d "{HERE}"\n{line}\n', encoding="utf-8")
            self.status.set("The worker will start when you log in to Windows.")
        else:
            STARTUP_CMD.unlink(missing_ok=True)
            self.status.set("Autostart removed.")

    # ------------------------------------------------------------ loop
    def _on_tab(self, _e: tk.Event) -> None:
        tab = self.nb.index("current")
        if tab == 1 and self.snapshot is None and self.grabber.frame is not None:
            self._take_snapshot()
        if tab == 2 and not self._relays_loaded and self.sb_url.get() and self.sb_key.get():
            self._relays_loaded = True  # load once; later visits keep unsaved edits
            self._load_relays()

    def _tick(self) -> None:
        try:
            while True:  # run what background threads handed over (Tk is single-threaded)
                try:
                    self._ui.get_nowait()()
                except queue.Empty:
                    break
            if self.nb.index("current") == 0:
                frame = self.grabber.frame
                c = self.preview
                if frame is not None:
                    cw, ch = max(c.winfo_width(), 200), max(c.winfo_height(), 200)
                    self._preview_photo, _ = to_photo(frame, cw, ch)
                    c.delete("all")
                    c.create_image(cw // 2, ch // 2, image=self._preview_photo)
                    h, w = frame.shape[:2]
                    c.create_text(12, 12, anchor="nw", fill="#7f7", font=("Segoe UI", 11, "bold"),
                                  text=f"Camera OK — {w}×{h}")
                elif self.grabber.error:
                    c.delete("all")
                    c.create_text(20, 20, anchor="nw", fill="#f88", text=f"Camera: {self.grabber.error}")
            running = self._worker_running()
            self.run_state.set("Worker: running" + (f" (pid {self.worker.pid})" if running else "") if running
                               else "Worker: not running")
            if int(time.monotonic() * 10) % 30 == 0:
                self._refresh_log()
        finally:
            self.after(100, self._tick)

    def _refresh_log(self) -> None:
        p = HERE / "logs" / "worker.log"
        if not p.exists():
            return
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
        except OSError:
            return
        self.log.delete("1.0", "end")
        self.log.insert("end", "\n".join(lines))
        self.log.see("end")

    def _close(self) -> None:
        self.grabber.stop()
        if self._worker_running() and messagebox.askyesno(
                APP_TITLE, "Keep the worker running in the background after closing this window?") is False:
            self._stop_worker()
        self.destroy()


def main(argv: list[str]) -> int:
    if "--worker" in argv:
        import main as worker

        return worker.main([a for a in argv if a != "--worker"])
    if sys.platform == "win32":
        try:  # crisp text on scaled (125-150 %) laptop screens
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    App().mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
