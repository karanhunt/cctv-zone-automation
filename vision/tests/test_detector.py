"""P10.4 — ONNX (OpenCV DNN) detector post-processing, no model needed."""

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("cv2")

from detector import decode, letterbox  # noqa: E402


def head(rows):
    """Build a fake YOLOv8 output (1, 84, N) from (cx, cy, w, h, person_score, other_score)."""
    out = np.zeros((1, 84, len(rows)), dtype=np.float32)
    for i, (cx, cy, w, h, p, other) in enumerate(rows):
        out[0, :4, i] = (cx, cy, w, h)
        out[0, 4, i] = p          # class 0 = person
        out[0, 5, i] = other      # class 1 = bicycle
    return out


def test_letterbox_pads_to_square_and_keeps_ratio():
    img = np.zeros((360, 640, 3), dtype=np.uint8)
    boxed, r, left, top = letterbox(img, 640)
    assert boxed.shape == (640, 640, 3)
    assert r == 1.0 and left == 0 and top == 140


def test_decode_keeps_people_maps_back_and_removes_overlaps():
    # frame 640×360 letterboxed into 640×640 → top padding 140
    out = head([
        (100, 240, 40, 100, 0.90, 0.0),   # person
        (102, 241, 40, 100, 0.80, 0.0),   # same person, overlapping → NMS removes
        (400, 300, 50, 120, 0.20, 0.0),   # too unsure
        (500, 300, 50, 120, 0.05, 0.95),  # a bicycle, not a person
    ])
    people = decode(out, 0.4, 1.0, 0, 140, 640, 360)
    assert len(people) == 1
    p = people[0]
    assert p["conf"] == pytest.approx(0.9)
    assert (p["x1"], p["y1"], p["x2"], p["y2"]) == pytest.approx((80, 50, 120, 150))


def test_decode_empty_and_clipping():
    assert decode(head([(10, 10, 5, 5, 0.1, 0)]), 0.4, 1.0, 0, 0, 640, 640) == []
    p = decode(head([(5, 5, 40, 40, 0.9, 0)]), 0.4, 1.0, 0, 0, 640, 640)[0]
    assert p["x1"] == 0 and p["y1"] == 0
