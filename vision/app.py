"""P10.4 — Zone Control: Windows setup app for the vision PC.

    python app.py              # open the setup app
    python app.py --worker     # run the vision worker (what "Start" uses; also the packaged .exe)

Steps (left sidebar): 1 Server (project URL + device keys) → 2 Camera → 3 Zones →
4 Relays (zone assignment, saved to Supabase) → 5 ESP32 (install firmware, Wi-Fi,
server settings over USB) → 6 Run (live view, background, start with Windows, log).
The top bar shows Server · Camera · ESP32 · Worker at a glance.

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


# ---------------- look and feel ----------------
BG = "#f4f6f9"
CARD = "#ffffff"
SIDEBAR = "#1e293b"
SIDEBAR_ACTIVE = "#334155"
ACCENT = "#2563eb"
TEXT = "#0f172a"
MUTED = "#64748b"
OK, WARN, BAD = "#16a34a", "#d97706", "#dc2626"


def apply_theme(root: tk.Tk) -> ttk.Style:
    style = ttk.Style(root)
    style.theme_use("clam")
    root.configure(bg=BG)
    base = ("Segoe UI", 10)
    style.configure(".", background=BG, foreground=TEXT, font=base)
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=CARD, relief="flat")
    style.configure("TLabel", background=BG, foreground=TEXT)
    style.configure("Card.TLabel", background=CARD)
    style.configure("Hint.TLabel", foreground=MUTED)
    style.configure("CardHint.TLabel", background=CARD, foreground=MUTED)
    style.configure("Title.TLabel", font=("Segoe UI", 16, "bold"))
    style.configure("Section.TLabel", background=CARD, font=("Segoe UI", 11, "bold"))
    style.configure("TLabelframe", background=CARD, bordercolor="#e2e8f0", relief="solid")
    style.configure("TLabelframe.Label", background=CARD, foreground=TEXT, font=("Segoe UI", 10, "bold"))
    style.configure("TButton", padding=(12, 6), background="#e2e8f0", borderwidth=0)
    style.map("TButton", background=[("active", "#cbd5e1"), ("disabled", "#eef2f7")])
    style.configure("Big.TButton", padding=(14, 8))
    style.configure("Accent.TButton", padding=(14, 8), background=ACCENT, foreground="white", borderwidth=0)
    style.map("Accent.TButton", background=[("active", "#1d4ed8"), ("disabled", "#93c5fd")])
    style.configure("TEntry", fieldbackground="white", padding=4)
    style.configure("TCheckbutton", background=BG)
    style.configure("Card.TCheckbutton", background=CARD)
    style.configure("TRadiobutton", background=BG)
    style.configure("Card.TRadiobutton", background=CARD)
    style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor="#e2e8f0")
    return style


class SideNav:
    """Left sidebar with numbered steps; same calls as ttk.Notebook (add/select/index/bind)."""

    def __init__(self, root: tk.Tk) -> None:
        self.bar = tk.Frame(root, bg=SIDEBAR, width=200)
        self.bar.pack(side="left", fill="y")
        self.bar.pack_propagate(False)
        tk.Label(self.bar, text="Zone Control", bg=SIDEBAR, fg="white", font=("Segoe UI", 15, "bold"),
                 anchor="w").pack(fill="x", padx=18, pady=(18, 0))
        tk.Label(self.bar, text="classroom setup", bg=SIDEBAR, fg="#94a3b8", anchor="w").pack(fill="x", padx=18,
                                                                                            pady=(0, 18))
        self.body = ttk.Frame(root)
        self.body.pack(side="left", fill="both", expand=True)
        self.frames: list[tk.Widget] = []
        self.buttons: list[tk.Label] = []
        self.current = 0
        self._callback = None

    def add(self, frame: tk.Widget, text: str) -> None:
        i = len(self.frames)
        b = tk.Label(self.bar, text=f"  {i + 1}   {text.strip()}", bg=SIDEBAR, fg="#e2e8f0", anchor="w",
                     font=("Segoe UI", 11), padx=12, pady=10, cursor="hand2")
        b.pack(fill="x", padx=8, pady=1)
        b.bind("<Button-1>", lambda e, i=i: self.select(i))
        self.frames.append(frame)
        self.buttons.append(b)
        if i == 0:
            self.select(0)

    def select(self, i: int) -> None:
        for f in self.frames:
            f.pack_forget()
        self.frames[i].pack(in_=self.body, fill="both", expand=True)
        for j, b in enumerate(self.buttons):
            b.configure(bg=SIDEBAR_ACTIVE if j == i else SIDEBAR, fg="white" if j == i else "#cbd5e1")
        self.current = i
        if self._callback:
            self._callback(None)

    def index(self, _what: str = "current") -> int:
        return self.current

    def bind(self, _event: str, callback) -> None:
        self._callback = callback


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

        apply_theme(self)
        self._esp_seen_s: float | None = None
        self._worker_seen_s: float | None = None
        self._server_ok: bool | None = None

        nb = SideNav(self)
        self.nb = nb
        header = ttk.Frame(nb.body, padding=(18, 12, 18, 0))
        header.pack(fill="x")
        self.pills: dict[str, tk.Label] = {}
        for name in ("Server", "Camera", "ESP32", "Worker"):
            lab = tk.Label(header, text=f"●  {name}", bg="#e2e8f0", fg=MUTED, padx=12, pady=4, font=("Segoe UI", 9, "bold"))
            lab.pack(side="left", padx=(0, 8))
            self.pills[name] = lab
        self.status = tk.StringVar(value="Step 1: enter the server details.")
        footer = tk.Label(nb.body, textvariable=self.status, anchor="w", bg="#e2e8f0", fg=TEXT, padx=14, pady=6)
        footer.pack(side="bottom", fill="x")
        page = lambda: ttk.Frame(nb.body, padding=18)  # noqa: E731
        self._build_server(page())
        self._build_camera(page())
        self._build_zones(page())
        self._build_relays(page())
        self._build_esp32(page())
        self._build_run(page())
        nb.bind("<<NotebookTabChanged>>", self._on_tab)
        self.after(500, self._refresh_overview)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(100, self._tick)

        src = source_from_env()
        if src is not None:
            self.status.set("Camera from settings: connecting…")
            self.grabber.start(src)

    # ------------------------------------------------------------ 1 Camera
    def _build_camera(self, f: ttk.Frame) -> None:
        self.nb.add(f, text="Camera")
        ttk.Label(f, text="Camera", style="Title.TLabel").pack(anchor="w", pady=(0, 10))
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
            messagebox.showinfo(APP_TITLE, "Stop the running worker first (step 6): a webcam can only be used by one program.")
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
        self.status.set("Camera saved. Next: step 3, draw the zones.")

    # ------------------------------------------------------------ 2 Zones
    def _build_zones(self, f: ttk.Frame) -> None:
        self.nb.add(f, text="Zones")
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
            messagebox.showinfo(APP_TITLE, "No picture yet — connect the camera in step 2 first.")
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
            self.status.set("Shift correction off. Restart the worker (step 6) to apply.")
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
        self.status.set("Zones saved. Next: step 4, assign the relays. " + note)
        if self._worker_running():
            messagebox.showinfo(APP_TITLE, "Restart the worker (step 6) to use the new zones.")

    # ------------------------------------------------------------ 3 Relays
    def _build_relays(self, f: ttk.Frame) -> None:
        self.nb.add(f, text="Relays")
        ttk.Label(f, text="Which relay belongs to which zone", style="Title.TLabel").pack(anchor="w", pady=(0, 4))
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
        ttk.Button(btns, text="Save to server", style="Accent.TButton", command=self._save_relays).pack(side="left")

    # ------------------------------------------------------------ 1 Server
    def _build_server(self, f: ttk.Frame) -> None:
        self.nb.add(f, text="Server")
        env = read_env(ENV_PATH)
        ttk.Label(f, text="Server (Supabase)", style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, style="Hint.TLabel", wraplength=760, justify="left", text=(
            "Enter these once. They are saved on this PC only (.env next to the app) and the ESP32 key "
            "is sent to the board in step 5. Find them with the project admin: the URL is in Supabase → "
            "Project Settings → API; the device keys come from scripts/gen_device_key.py.")).pack(anchor="w", pady=(4, 14))
        card = ttk.Frame(f, style="Card.TFrame", padding=18)
        card.pack(anchor="w", fill="x")
        self.sb_url = tk.StringVar(value=env.get("SUPABASE_URL", ""))
        self.sb_key = tk.StringVar(value=env.get("VISION_DEVICE_KEY", ""))
        self.esp_key = tk.StringVar(value=env.get("ESP32_DEVICE_KEY", ""))
        fields = (("Project URL", self.sb_url, "", "https://<ref>.supabase.co"),
                  ("Vision device key (this PC)", self.sb_key, "•", "lets this PC send zone counts"),
                  ("ESP32 device key", self.esp_key, "•", "sent to the relay board in step 5"))
        for r, (label, var, show, hint) in enumerate(fields):
            ttk.Label(card, text=label, style="Card.TLabel").grid(row=r * 2, column=0, sticky="w", pady=(6, 0))
            ttk.Entry(card, textvariable=var, width=60, show=show).grid(row=r * 2, column=1, sticky="w", padx=12, pady=(6, 0))
            ttk.Label(card, text=hint, style="CardHint.TLabel").grid(row=r * 2 + 1, column=1, sticky="w", padx=12)
        btns = ttk.Frame(f)
        btns.pack(anchor="w", pady=14)
        ttk.Button(btns, text="Save and test connection", style="Accent.TButton",
                   command=self._save_server).pack(side="left")
        self.server_result = tk.StringVar(value="")
        ttk.Label(f, textvariable=self.server_result, wraplength=760, justify="left").pack(anchor="w")

    def _save_server(self) -> None:
        url, key = self.sb_url.get().strip().rstrip("/"), self.sb_key.get().strip()
        if not url.startswith("https://"):
            messagebox.showerror(APP_TITLE, "The project URL starts with https://")
            return
        self.sb_url.set(url)
        write_env(ENV_PATH, {"SUPABASE_URL": url, "VISION_DEVICE_KEY": key, "ESP32_DEVICE_KEY": self.esp_key.get().strip()})
        try:
            client = self._client()
        except RuntimeError as e:
            messagebox.showerror(APP_TITLE, str(e))
            return

        def done(data: dict) -> None:
            self._server_ok = True
            self._apply_overview(data)
            n = len(data.get("relays", []))
            self.server_result.set(f"✔ Connected. The room has {n} relays. Next: step 2, the camera.")
            self.status.set("Server saved and reachable.")

        def job():
            try:
                return client.overview()
            except Exception:
                self._server_ok = False
                raise

        self._in_thread(job, done, "Testing the connection…")

    def _refresh_overview(self) -> None:
        """Every 15 s: is the server reachable, when did the ESP32 / worker last check in?"""
        self.after(15000, self._refresh_overview)
        if not self.sb_url.get().strip() or not self.sb_key.get().strip():
            return
        client = self._client()

        def work() -> None:
            try:
                data = client.overview()
                self._server_ok = True
                self._ui.put(lambda: self._apply_overview(data))
            except Exception:
                self._server_ok = False

        threading.Thread(target=work, daemon=True).start()

    def _apply_overview(self, data: dict) -> None:
        st = data.get("status") or {}
        self._esp_seen_s = st.get("esp32_seen_s")
        self._worker_seen_s = st.get("vision_seen_s")

    def _pill(self, name: str, colour: str, text: str) -> None:
        lab = self.pills[name]
        bg = {OK: "#dcfce7", WARN: "#fef3c7", BAD: "#fee2e2"}.get(colour, "#e2e8f0")
        lab.configure(text=f"●  {text}", fg=colour, bg=bg)

    def _update_pills(self) -> None:
        if self._server_ok is None:
            self._pill("Server", MUTED, "Server: not checked" if self.sb_url.get() else "Server: not set")
        else:
            self._pill("Server", OK if self._server_ok else BAD, "Server OK" if self._server_ok else "Server unreachable")
        if self.grabber.frame is not None:
            self._pill("Camera", OK, "Camera OK")
        elif self.grabber.error:
            self._pill("Camera", BAD, "Camera: " + self.grabber.error[:30])
        else:
            self._pill("Camera", MUTED, "Camera: not connected")

        def seen(name: str, s: float | None, label: str) -> None:
            if s is None:
                self._pill(name, MUTED, f"{label}: never seen")
            elif s <= 15:
                self._pill(name, OK, f"{label} online")
            else:
                mins = int(s // 60)
                self._pill(name, BAD, f"{label} offline ({mins} min)" if mins else f"{label} offline")

        seen("ESP32", self._esp_seen_s, "ESP32")
        if self._worker_running():
            self._pill("Worker", OK, "Worker running here")
        else:
            seen("Worker", self._worker_seen_s, "Worker")

    # ------------------------------------------------------------ 5 ESP32
    def _build_esp32(self, f: ttk.Frame) -> None:
        self.nb.add(f, text="ESP32")
        ttk.Label(f, text="Relay board (ESP32)", style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, style="Hint.TLabel", wraplength=780, justify="left", text=(
            "Connect the ESP32 to this PC with a USB data cable. Install the firmware once (updates keep "
            "the saved Wi-Fi and keys), then send the Wi-Fi and server settings. The ESP32 needs a 2.4 GHz "
            "Wi-Fi with a normal password (phone hotspot: turn on 'Maximize Compatibility').")).pack(anchor="w", pady=(4, 12))
        from esp32_tool import bundled_firmware, bundled_version

        self._fw_dir = bundled_firmware()
        c1 = ttk.LabelFrame(f, text="1  Find the board", padding=12)
        c1.pack(fill="x")
        self.esp_port = tk.StringVar()
        self.esp_ports = ttk.Combobox(c1, textvariable=self.esp_port, state="readonly", width=55)
        self.esp_ports.pack(side="left")
        ttk.Button(c1, text="Search again", command=self._esp_find).pack(side="left", padx=8)

        c2 = ttk.LabelFrame(f, text="2  Install firmware", padding=12)
        c2.pack(fill="x", pady=10)
        ver = bundled_version(self._fw_dir) if self._fw_dir else "missing"
        ttk.Label(c2, text=f"Zone Control firmware {ver}", style="Card.TLabel").pack(side="left")
        self.esp_progress = ttk.Progressbar(c2, length=220, maximum=100)
        self.esp_progress.pack(side="left", padx=12)
        self.esp_install_btn = ttk.Button(c2, text="Install firmware", style="Accent.TButton", command=self._esp_install)
        self.esp_install_btn.pack(side="left")
        if not self._fw_dir:
            self.esp_install_btn.state(["disabled"])

        c3 = ttk.LabelFrame(f, text="3  Wi-Fi and server settings", padding=12)
        c3.pack(fill="x")
        self.esp_ssid = tk.StringVar()
        self.esp_pass = tk.StringVar()
        self.esp_ap = tk.StringVar()
        rows = (("Wi-Fi name (2.4 GHz)", self.esp_ssid, ""), ("Wi-Fi password", self.esp_pass, "•"),
                ("Setup-network password (optional)", self.esp_ap, "•"))
        for r, (label, var, show) in enumerate(rows):
            ttk.Label(c3, text=label, style="Card.TLabel").grid(row=r, column=0, sticky="w", pady=3)
            ttk.Entry(c3, textvariable=var, width=40, show=show).grid(row=r, column=1, sticky="w", padx=10, pady=3)
        ttk.Label(c3, style="CardHint.TLabel", text="The project URL and ESP32 key from step 1 are sent too. "
                  "Leave a field empty to keep what the board already has.").grid(row=3, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Button(c3, text="Send to ESP32", style="Accent.TButton", command=self._esp_send).grid(row=0, column=2, rowspan=2, padx=12)

        c4 = ttk.LabelFrame(f, text="4  Status", padding=12)
        c4.pack(fill="both", expand=True, pady=10)
        top = ttk.Frame(c4, style="Card.TFrame")
        top.pack(fill="x")
        ttk.Button(top, text="Read status", command=self._esp_status).pack(side="left")
        ttk.Button(top, text="Restart board", command=self._esp_reboot).pack(side="left", padx=8)
        self.esp_info = tk.StringVar(value="Press 'Read status'.")
        ttk.Label(c4, textvariable=self.esp_info, style="Card.TLabel", justify="left", font=("Consolas", 10)).pack(anchor="w", pady=8)

    def _esp_find(self) -> None:
        from esp32_tool import find_boards

        boards = find_boards()
        self.esp_ports["values"] = [f"{b.port} — {b.description}" for b in boards]
        if boards:
            self.esp_ports.current(0)
            self.status.set(f"Found {len(boards)} board(s).")
        else:
            self.esp_port.set("")
            self.status.set("No ESP32 found. Use a USB DATA cable; install the CP210x/CH340 driver if needed.")

    def _esp_selected(self) -> str | None:
        v = self.esp_port.get()
        if not v:
            messagebox.showinfo(APP_TITLE, "Connect the ESP32 and press 'Search again'.")
            return None
        return v.split(" — ", 1)[0]

    def _esp_install(self) -> None:
        port = self._esp_selected()
        if not port or not self._fw_dir:
            return
        from esp32_tool import flash

        self.esp_install_btn.state(["disabled"])
        self.esp_progress["value"] = 0
        fw = self._fw_dir

        def job():
            flash(port, fw, lambda p: self._ui.put(lambda: self.esp_progress.configure(value=p)))
            time.sleep(4)  # let it boot
            return True

        def done(_r):
            self.esp_install_btn.state(["!disabled"])
            self.status.set("Firmware installed. Now send the Wi-Fi and server settings.")
            self._esp_status()

        self._in_thread(job, done, f"Installing firmware on {port}… (about 30 s, don't unplug)")
        self.after(60000, lambda: self.esp_install_btn.state(["!disabled"]))

    def _esp_send(self) -> None:
        port = self._esp_selected()
        if not port:
            return
        from esp32_tool import Esp32Link, settings_command

        try:
            cmd = settings_command(url=self.sb_url.get(), key=self.esp_key.get(), ssid=self.esp_ssid.get(),
                                   password=self.esp_pass.get(), ap_password=self.esp_ap.get())
        except ValueError as e:
            messagebox.showerror(APP_TITLE, str(e))
            return

        def job():
            Esp32Link(port).send_settings(cmd)
            time.sleep(12)  # give it time to join the Wi-Fi and sync once
            return Esp32Link(port).info()

        self._in_thread(job, self._esp_show, "Sending settings… then waiting for the board to connect (~15 s)")

    def _esp_status(self) -> None:
        port = self._esp_selected()
        if not port:
            return
        from esp32_tool import Esp32Link

        self._in_thread(lambda: Esp32Link(port).info(), self._esp_show, "Reading the board…")

    def _esp_show(self, info: dict) -> None:
        from esp32_tool import describe_status

        self.esp_info.set("\n".join(describe_status(info)))
        self.status.set("Board status updated.")

    def _esp_reboot(self) -> None:
        port = self._esp_selected()
        if not port:
            return
        from esp32_tool import Esp32Link

        self._in_thread(lambda: Esp32Link(port).reboot(), lambda _r: self.status.set("Board restarting…"), "Restarting…")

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
            "Saved. The worker uses the new assignment within a few seconds. Next: step 5, the ESP32.")), "Saving…")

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
        self.nb.add(f, text="Run")
        ttk.Label(f, text="Run the camera program", style="Title.TLabel").pack(anchor="w", pady=(0, 10))
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Button(top, text="Open live view (check it works)", style="Accent.TButton",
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
        self.log = tk.Text(f, height=24, wrap="none", font=("Consolas", 9), bg="#0f172a", fg="#cbd5e1",
                           relief="flat", padx=10, pady=8)
        self.log.pack(fill="both", expand=True, pady=6)

    def _worker_running(self) -> bool:
        return self.worker is not None and self.worker.poll() is None

    def _start_worker(self, debug: bool) -> None:
        if self._worker_running():
            messagebox.showinfo(APP_TITLE, "The worker is already running. Press Stop first.")
            return
        if not ZONES_PATH.exists():
            messagebox.showerror(APP_TITLE, "Save the zones first (step 3).")
            return
        env = read_env(ENV_PATH)
        if not env.get("RTSP_URL") or not env.get("SUPABASE_URL") or not env.get("VISION_DEVICE_KEY"):
            messagebox.showerror(APP_TITLE, "Save the server (step 1) and the camera (step 2) first.")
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
    def _on_tab(self, _e: tk.Event | None) -> None:
        tab = self.nb.index("current")
        if tab == 2 and self.snapshot is None and self.grabber.frame is not None:
            self._take_snapshot()
        if tab == 4 and not getattr(self, "_esp_scanned", False):
            self._esp_scanned = True
            self._esp_find()
        if tab == 3 and not self._relays_loaded and self.sb_url.get() and self.sb_key.get():
            self._relays_loaded = True  # load once; later visits keep unsaved edits
            self._load_relays()

    def _tick(self) -> None:
        try:
            while True:  # run what background threads handed over (Tk is single-threaded)
                try:
                    self._ui.get_nowait()()
                except queue.Empty:
                    break
            self._update_pills()
            if self.nb.index("current") == 1:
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


def esp32_cli(action: str, port: str) -> int:
    """Support/diagnostics without the window: ZoneControl.exe --esp32-info COM3 | --esp32-flash COM3.
    Output goes to logs/esp32.log (the packaged app has no console)."""
    import json

    from esp32_tool import Esp32Link, bundled_firmware, describe_status, flash

    log = HERE / "logs" / "esp32.log"
    log.parent.mkdir(exist_ok=True)
    with log.open("a", encoding="utf-8") as out:
        out.write(f"\n{time.strftime('%Y-%m-%d %H:%M:%S')} {action} {port}\n")
        try:
            if action == "--esp32-flash":
                fw = bundled_firmware()
                if fw is None:
                    raise RuntimeError("no bundled firmware")
                flash(port, fw, lambda p: out.write(f"  {p}%\n") if p % 25 == 0 else None)
                time.sleep(4)
            info = Esp32Link(port).info()
            out.write("\n".join("  " + ln for ln in describe_status(info)) + "\n")
            out.write("  raw: " + json.dumps({k: v for k, v in info.items() if k != "ap_password"}) + "\n")
            return 0
        except Exception as e:
            out.write(f"  ERROR: {e}\n")
            return 1


def main(argv: list[str]) -> int:
    if "--worker" in argv:
        import main as worker

        return worker.main([a for a in argv if a != "--worker"])
    if argv[:1] in (["--esp32-info"], ["--esp32-flash"]) and len(argv) == 2:
        return esp32_cli(argv[0], argv[1])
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
