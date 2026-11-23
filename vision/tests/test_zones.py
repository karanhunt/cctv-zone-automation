import pytest

from zones import count_people, parse_zones, person_point, point_in_polygon, zone_of

# 2×2 grid (PRD §7): A top-left, B top-right, C bottom-left, D bottom-right.
GRID = parse_zones({
    "A": [[0.0, 0.0], [0.5, 0.0], [0.5, 0.5], [0.0, 0.5]],
    "B": [[0.5, 0.0], [1.0, 0.0], [1.0, 0.5], [0.5, 0.5]],
    "C": [[0.0, 0.5], [0.5, 0.5], [0.5, 1.0], [0.0, 1.0]],
    "D": [[0.5, 0.5], [1.0, 0.5], [1.0, 1.0], [0.5, 1.0]],
})


def box(cx: float, bottom: float, w: int = 640, h: int = 480) -> dict[str, float]:
    """A 40×100 px box whose bottom-centre is at normalised (cx, bottom)."""
    x, y = cx * w, bottom * h
    return {"x1": x - 20, "y1": y - 100, "x2": x + 20, "y2": y, "conf": 0.9}


def test_person_point_is_bottom_centre():
    assert person_point({"x1": 100, "y1": 50, "x2": 200, "y2": 240}, 640, 480) == (150 / 640, 0.5)


@pytest.mark.parametrize("pt,zone", [
    ((0.25, 0.25), "A"), ((0.75, 0.25), "B"), ((0.25, 0.75), "C"), ((0.75, 0.75), "D"),
])
def test_point_inside_each_zone(pt, zone):
    assert zone_of(pt, GRID) == zone


def test_point_on_shared_boundary_counts_once_first_zone_wins():
    assert zone_of((0.5, 0.25), GRID) == "A"   # A|B edge
    assert zone_of((0.5, 0.5), GRID) == "A"    # centre corner of all four
    assert zone_of((0.75, 0.5), GRID) == "B"   # B|D edge


def test_point_outside_all_zones_is_ignored():
    trapezoid = parse_zones({
        "A": [[0.1, 0.4], [0.5, 0.4], [0.5, 0.7], [0.0, 0.7]],
        "B": [[0.5, 0.4], [0.9, 0.4], [1.0, 0.7], [0.5, 0.7]],
        "C": [[0.0, 0.7], [0.5, 0.7], [0.5, 1.0], [0.0, 1.0]],
        "D": [[0.5, 0.7], [1.0, 0.7], [1.0, 1.0], [0.5, 1.0]],
    })
    assert zone_of((0.5, 0.2), trapezoid) is None    # above the seating area (e.g. a doorway)
    assert zone_of((0.02, 0.45), trapezoid) is None  # outside the slanted edge of A
    assert zone_of((0.2, 0.5), trapezoid) == "A"


def test_concave_polygon():
    l_shape = [(0, 0), (1, 0), (1, 0.5), (0.5, 0.5), (0.5, 1), (0, 1)]
    assert point_in_polygon((0.25, 0.75), l_shape)
    assert not point_in_polygon((0.75, 0.75), l_shape)


def test_count_people_per_zone():
    people = [box(0.25, 0.3), box(0.3, 0.4), box(0.75, 0.9), box(0.5, 1.2)]  # last one off-frame
    assert count_people(people, 640, 480, GRID) == {"A": 2, "B": 0, "C": 0, "D": 1}


def test_count_people_empty():
    assert count_people([], 640, 480, GRID) == {"A": 0, "B": 0, "C": 0, "D": 0}


@pytest.mark.parametrize("data", [
    {},                                                                        # no zone drawn
    {k: [] for k in "ABCD"},                                                   # all empty
    {k: [[0, 0], [1, 0]] for k in "ABCD"},                                     # < 3 points
    {k: [[0, 0], [1, 0], [1, 1.5]] for k in "ABCD"},                           # outside 0..1
    {**{k: [[0, 0], [1, 0], [1, 1]] for k in "ABCD"}, "E": [[0, 0], [1, 0], [1, 1]]},
])
def test_parse_zones_rejects_bad_files(data):
    with pytest.raises(ValueError):
        parse_zones(data)


def test_P10_unused_zones_and_many_corners():
    z = parse_zones({"A": [[0, 0.5], [0.3, 0.45], [0.5, 0.6], [0.45, 1], [0, 1]], "C": []})
    assert z["B"] == [] and z["C"] == [] and z["D"] == []
    assert len(z["A"]) == 5
    assert zone_of((0.2, 0.8), z) == "A"
    assert zone_of((0.9, 0.9), z) is None
    assert count_people([box(0.2, 0.8), box(0.9, 0.9)], 640, 480, z) == {"A": 1, "B": 0, "C": 0, "D": 0}



# ---- person close to the camera / hand-drawn edges (found with a webcam, 2026-11-23) ----

from zones import distance_to_polygon  # noqa: E402

WEBCAM_A = parse_zones({"A": [[0.03, 0.02], [0.34, 0.02], [0.43, 0.96], [0.02, 0.98]]})


def test_box_cut_off_at_the_bottom_uses_middle_of_body():
    # 640×480 frame, person close to the webcam: box goes to the frame bottom
    box = {"x1": 20, "y1": 90, "x2": 330, "y2": 480}
    assert person_point(box, 640, 480) == pytest.approx((175 / 640, 285 / 480))
    assert count_people([box], 640, 480, WEBCAM_A)["A"] == 1


def test_normal_box_still_uses_feet():
    box = {"x1": 100, "y1": 100, "x2": 200, "y2": 400}
    assert person_point(box, 640, 480) == pytest.approx((150 / 640, 400 / 480))


def test_point_just_outside_a_zone_counts_for_the_nearest_zone():
    z = parse_zones({"A": [[0.1, 0.1], [0.4, 0.1], [0.4, 0.9], [0.1, 0.9]], "B": [[0.6, 0.1], [0.9, 0.1], [0.9, 0.9], [0.6, 0.9]]})
    assert zone_of((0.42, 0.5), z) == "A"           # 0.02 outside A
    assert zone_of((0.58, 0.5), z) == "B"           # 0.02 outside B
    assert zone_of((0.5, 0.5), z) is None           # 0.10 from both
    assert distance_to_polygon((0.25, 0.5), z["A"]) == 0
