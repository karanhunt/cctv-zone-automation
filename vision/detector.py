"""P5.2 — Person detection with pretrained YOLOv8n (FR-V3). Class 0 = person only."""

from __future__ import annotations

from typing import Any

PERSON_CLASS = 0
DEFAULT_CONF = 0.40
DEFAULT_IMGSZ = 640


class Detector:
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
