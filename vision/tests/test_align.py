"""P10.3 — zone alignment when the camera is nudged."""

from __future__ import annotations

import math

import pytest

from align import (
    FAILS_BEFORE_MOVED, IDENTITY, Reference, ZoneAligner, acceptable, apply, describe, estimate,
    features, to_normalised, transform_zones,
)

ZONES = {"A": [(0.1, 0.5), (0.4, 0.5), (0.4, 0.9), (0.1, 0.9)], "B": [], "C": [], "D": []}


def shift(dx: float, dy: float):
    return ((1.0, 0.0, dx), (0.0, 1.0, dy))


def test_identity_keeps_zones():
    assert transform_zones(ZONES, IDENTITY) == ZONES


def test_shift_moves_points_and_clamps_to_frame():
    z = transform_zones(ZONES, shift(0.05, -0.02))
    assert z["A"][0] == pytest.approx((0.15, 0.48))
    z = transform_zones({"A": [(0.98, 0.99), (0.5, 0.5), (0.2, 0.2)]}, shift(0.1, 0.1))
    assert z["A"][0] == (1.0, 1.0)


def test_acceptable_small_nudge_but_not_big_moves():
    assert acceptable(IDENTITY)
    assert acceptable(shift(0.1, -0.05))
    assert not acceptable(shift(0.4, 0.0))               # pointed somewhere else
    r = math.radians(30)
    assert not acceptable(((math.cos(r), -math.sin(r), 0), (math.sin(r), math.cos(r), 0)))
    assert not acceptable(((1.5, 0, 0), (0, 1.5, 0)))    # zoomed in a lot


def test_describe_rotation_and_scale():
    r = math.radians(5)
    s, rot, dx, dy = describe(((1.1 * math.cos(r), -1.1 * math.sin(r), 0.01), (1.1 * math.sin(r), 1.1 * math.cos(r), 0.02)))
    assert s == pytest.approx(1.1)
    assert rot == pytest.approx(5)
    assert (dx, dy) == (0.01, 0.02)


def test_pixel_to_normalised_affine():
    # 10 px right on a 640×360 frame = 10/640 normalised
    m = to_normalised([[1, 0, 10], [0, 1, -18]], 640, 360)
    assert apply(m, (0.5, 0.5)) == pytest.approx((0.5 + 10 / 640, 0.5 - 18 / 360))


class FakeEstimator:
    def __init__(self, results):
        self.results = list(results)

    def __call__(self, ref, image):
        return self.results.pop(0)


def test_aligner_follows_small_shift_and_reports_moved_after_repeated_failures():
    al = ZoneAligner(ZONES, Reference(None, None))
    est = FakeEstimator([(shift(0.02, 0), 200)] + [(None, 3)] * FAILS_BEFORE_MOVED + [(IDENTITY, 150)])
    al.check(None, 0, est)
    assert al.zones["A"][0] == pytest.approx((0.12, 0.5)) and not al.moved
    for i in range(FAILS_BEFORE_MOVED):
        al.check(None, 60 * (i + 1), est)
    assert al.moved                      # hold state, ask for re-marking
    assert al.zones["A"][0] == pytest.approx((0.12, 0.5))  # last good zones kept meanwhile
    al.check(None, 999, est)
    assert not al.moved and al.zones == transform_zones(ZONES, IDENTITY)


def test_aligner_big_move_counts_as_failure():
    al = ZoneAligner(ZONES, Reference(None, None))
    est = FakeEstimator([(shift(0.5, 0), 300)] * FAILS_BEFORE_MOVED)
    for i in range(FAILS_BEFORE_MOVED):
        al.check(None, i * 60, est)
    assert al.moved


def test_aligner_disabled_without_reference():
    al = ZoneAligner(ZONES, None)
    assert not al.enabled and not al.due(0)


def test_aligner_due_every_check_interval():
    al = ZoneAligner(ZONES, Reference(None, None))
    assert al.due(0)
    al.check(None, 0, FakeEstimator([(IDENTITY, 100)]))
    assert not al.due(30) and al.due(60)


# ---- real ORB matching on a synthetic textured "room" ----

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")


def scene(dx_px: int = 0, dy_px: int = 0):
    rng = np.random.default_rng(7)
    big = (rng.random((420, 720)) * 255).astype(np.uint8)
    big = cv2.GaussianBlur(big, (5, 5), 0)
    for i in range(40):  # some strong shapes like boards/doors
        x, y = int(rng.integers(20, 680)), int(rng.integers(20, 380))
        cv2.rectangle(big, (x, y), (x + int(rng.integers(10, 40)), y + int(rng.integers(10, 40))), int(rng.integers(0, 255)), -1)
    m = np.float32([[1, 0, dx_px], [0, 1, dy_px]])
    shifted = cv2.warpAffine(big, m, (720, 420), borderMode=cv2.BORDER_REFLECT)
    return cv2.cvtColor(shifted[30:390, 40:680], cv2.COLOR_GRAY2BGR)  # 640×360 crop


def test_real_matching_finds_a_small_shift():
    ref = features(scene())
    assert ref is not None
    m, n = estimate(ref, scene(dx_px=12, dy_px=-8))
    assert m is not None and n >= 25
    _, _, dx, dy = describe(m)
    assert dx == pytest.approx(12 / 640, abs=0.004)
    assert dy == pytest.approx(-8 / 360, abs=0.006)
    assert acceptable(m)


def test_real_matching_fails_on_a_different_view():
    ref = features(scene())
    rng = np.random.default_rng(99)
    other = cv2.cvtColor((rng.random((360, 640)) * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    m, _ = estimate(ref, other)
    assert m is None or not acceptable(m)


def test_reference_saves_numbers_only(tmp_path):
    ref = features(scene())
    p = tmp_path / "zones_ref.npz"
    ref.save(p)
    back = Reference.load(p)
    assert back.points.shape == ref.points.shape and back.descriptors.dtype == np.uint8
    with np.load(p) as d:
        assert set(d.files) == {"points", "descriptors"}  # no image stored (rule 8)



def test_dark_or_blank_picture_is_not_a_failure():
    al = ZoneAligner(ZONES, Reference(None, None))
    est = FakeEstimator([(None, -1)] * 5)
    for i in range(5):
        al.check(None, i * 60, est)
    assert al.fails == 0 and not al.holding and not al.moved


def test_real_blank_frame_returns_cannot_tell():
    ref = features(scene())
    grey = np.full((360, 640, 3), 128, dtype=np.uint8)
    assert estimate(ref, grey) == (None, -1)



def test_people_are_masked_out_of_matching():
    """A big 'person' pasted over half the frame must not break the match."""
    ref = features(scene())
    cur = scene(dx_px=6)
    cur[:, :300] = 255 - cur[:, :300]          # half the picture changes (a person in front of the lens)
    person = [{"x1": 0, "y1": 0, "x2": 300, "y2": 360}]
    m, n = estimate(ref, cur, person)
    assert m is not None and acceptable(m) and n >= 15
