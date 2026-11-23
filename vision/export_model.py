"""Create yolov8n.onnx once (pretrained YOLOv8n, COCO; person = class 0).

    pip install -r requirements-export.txt
    python export_model.py

The worker and the packaged app run this file with OpenCV — PyTorch is not needed after this.
YOLOv8 weights are AGPL-3.0 (fine for this academic project; check before commercial use).
"""

from pathlib import Path

from ultralytics import YOLO

HERE = Path(__file__).resolve().parent

if __name__ == "__main__":
    out = YOLO("yolov8n.pt").export(format="onnx", imgsz=640, opset=12, simplify=False, dynamic=False)
    target = HERE / "yolov8n.onnx"
    if Path(out).resolve() != target:
        Path(out).replace(target)
    print("written", target)
