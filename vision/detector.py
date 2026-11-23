"""P5.2 — Person detection with pretrained YOLOv8n (FR-V3). Class 0 = person only.

Two back-ends, same model, same output:
- `OnnxDetector`: yolov8n.onnx run by OpenCV's DNN module — no PyTorch needed, so the
  packaged Windows app stays small (P10.4). Used when yolov8n.onnx is present.
- `UltralyticsDetector`: yolov8n.pt via ultralytics/PyTorch (development; downloads the
  weights on first use).
Make the ONNX file once with:  python -c "from ultralytics import YOLO; YOLO('yolov8n.pt').export(format='onnx', opset=12)"
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

PERSON_CLASS = 0
DEFAULT_CONF = 0.40
DEFAULT_IMGSZ = 640
NMS_IOU = 0.45



class UltralyticsDetector:
    def __init__(self, model_path: str = "yolov8n.pt", conf: float = DEFAULT_CONF,
                 imgsz: int = DEFAULT_IMGSZ, device: str | None = None) -> None:
        from ultralytics import YOLO  # heavy import; only when the worker really runs

        # Downloads yolov8n.pt (~6 MB) on first use; *.pt is gitignored.
        self._model = YOLO(model_path)
        self._conf = conf
        self._imgsz = imgsz
        self._device = device  # None = auto (CUDA if available, else CPU)

    def detect(self, image: Any) -> list[dict[str, float]]:
        """People in the frame as [{conf, x1, y1, x2, y2}] in pixel coordinates."""
        results = self._model(image, classes=[PERSON_CLASS], conf=self._conf, imgsz=self._imgsz,
                              device=self._device, verbose=False)
        people: list[dict[str, float]] = []
        for r in results:
            for box in r.boxes:
                x1, y1, x2, y2 = (float(v) for v in box.xyxy[0].tolist())
                people.append({"conf": float(box.conf[0]), "x1": x1, "y1": y1, "x2": x2, "y2": y2})
        return people


def letterbox(image: Any, size: int) -> tuple[Any, float, float, float]:
    """Resize keeping the aspect ratio and pad to size×size (grey), like ultralytics."""
    import cv2

    h, w = image.shape[:2]
    r = min(size / h, size / w)
    nw, nh = round(w * r), round(h * r)
    resized = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_LINEAR)
    pad_x, pad_y = (size - nw) / 2, (size - nh) / 2
    top, left = round(pad_y - 0.1), round(pad_x - 0.1)
    out = cv2.copyMakeBorder(resized, top, size - nh - top, left, size - nw - left,
                             cv2.BORDER_CONSTANT, value=(114, 114, 114))
    return out, r, left, top


def decode(output: Any, conf: float, r: float, left: float, top: float, w: int, h: int,
           iou: float = NMS_IOU) -> list[dict[str, float]]:
    """YOLOv8 head (1, 84, N) → person boxes in original pixels, after NMS."""
    import cv2
    import numpy as np

    pred = np.squeeze(output, 0).T            # (N, 84): cx, cy, bw, bh, 80 class scores
    scores = pred[:, 4 + PERSON_CLASS]
    keep = scores >= conf
    pred, scores = pred[keep], scores[keep]
    if len(pred) == 0:
        return []
    cx, cy, bw, bh = pred[:, 0], pred[:, 1], pred[:, 2], pred[:, 3]
    x1 = (cx - bw / 2 - left) / r
    y1 = (cy - bh / 2 - top) / r
    x2 = (cx + bw / 2 - left) / r
    y2 = (cy + bh / 2 - top) / r
    boxes = [[float(a), float(b), float(c - a), float(d - b)] for a, b, c, d in zip(x1, y1, x2, y2)]
    idx = cv2.dnn.NMSBoxes(boxes, [float(s) for s in scores], conf, iou)
    people = []
    for i in np.array(idx).flatten():
        people.append({
            "conf": float(scores[i]),
            "x1": float(np.clip(x1[i], 0, w)), "y1": float(np.clip(y1[i], 0, h)),
            "x2": float(np.clip(x2[i], 0, w)), "y2": float(np.clip(y2[i], 0, h)),
        })
    return people


class OnnxDetector:
    def __init__(self, model_path: str | Path, conf: float = DEFAULT_CONF, imgsz: int = DEFAULT_IMGSZ) -> None:
        import cv2

        self._net = cv2.dnn.readNetFromONNX(str(model_path))
        self._conf = conf
        self._imgsz = imgsz

    def detect(self, image: Any) -> list[dict[str, float]]:
        import cv2

        h, w = image.shape[:2]
        boxed, r, left, top = letterbox(image, self._imgsz)
        blob = cv2.dnn.blobFromImage(boxed, 1 / 255.0, (self._imgsz, self._imgsz), swapRB=True)
        self._net.setInput(blob)
        return decode(self._net.forward(), self._conf, r, left, top, w, h)


def Detector(model_dir: Path | None = None, conf: float = DEFAULT_CONF):  # noqa: N802 — factory
    """ONNX (no PyTorch) if yolov8n.onnx is next to the worker, otherwise ultralytics."""
    import sys

    from config import HERE

    bundle = Path(getattr(sys, "_MEIPASS", HERE))  # inside the packaged app
    for folder in (model_dir, HERE, bundle):
        if folder is not None and (folder / "yolov8n.onnx").exists():
            return OnnxDetector(folder / "yolov8n.onnx", conf)
    try:
        return UltralyticsDetector(conf=conf)
    except ImportError:
        raise SystemExit("yolov8n.onnx not found — create it once with: "
                         "pip install -r requirements-export.txt && python export_model.py") from None
