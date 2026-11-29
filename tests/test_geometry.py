import math

import pytest

from ramp.geometry import DesignError, area, bbox, build_design, bulge_points
from ramp.params import RampParams


def test_default_footprint_matches_parameters():
    d = build_design(RampParams())
    pts = [q for s in d.slabs for q in s.section] + d.sides[0].profile
    x0, z0, x1, z1 = bbox(pts)
    assert x0 == pytest.approx(0, abs=1e-6)
    assert x1 == pytest.approx(1500)
    assert z0 == pytest.approx(0, abs=1e-6)
    assert z1 == pytest.approx(600)


def test_deck_meets_landing_and_floor():
    d = build_design(RampParams())
    deck = next(s for s in d.slabs if s.code == "P2")
    zs = [q[1] for q in deck.section]
    assert min(zs) == pytest.approx(0, abs=1e-6)       # sits on the floor
    assert max(zs) == pytest.approx(600)               # flush with the landing top
    assert d.derived.angle_deg == pytest.approx(math.degrees(math.atan2(600, 1250 + d.derived.tip_offset)))


def test_cross_panel_span_fits_dados():
    p = RampParams()
    d = build_design(p)
    for s in d.slabs:
        assert s.y0 > p.thickness - p.dado_depth - 1e-6
        assert s.y1 < p.width - p.thickness + p.dado_depth + 1e-6
        assert s.y1 - s.y0 == pytest.approx(d.derived.panel_span)


def test_side_panels_are_mirrored_flats():
    d = build_design(RampParams())
    r = next(f for f in d.flats if f.code == "P1-R")
    l = next(f for f in d.flats if f.code == "P1-L")
    assert r.size == pytest.approx(l.size)
    assert sorted(round(w - x, 3) for x, _ in r.outline for w in [r.size[0]]) == \
        sorted(round(x, 3) for x, _ in l.outline)


def test_window_inside_panel_and_closed():
    d = build_design(RampParams())
    side = d.flats[0]
    win = bulge_points(side.cutouts[0])
    wx0, wy0, wx1, wy1 = bbox(win)
    x0, y0, x1, y1 = bbox(side.outline)
    assert x0 < wx0 and wx1 < x1 and y0 < wy0 and wy1 < y1
    assert abs(area(win)) > 1e4


def test_window_options():
    d = build_design(RampParams(window="left"))
    assert [s.window is not None for s in d.sides] == [False, True]   # right, left
    d = build_design(RampParams(window="none"))
    assert all(s.window is None for s in d.sides)


def test_holes_lie_inside_pockets():
    d = build_design(RampParams())
    side = d.flats[0]
    for hx, hy, _ in side.holes:
        inside = False
        for pk in side.pockets:
            px0, py0, px1, py1 = bbox(pk)
            if px0 - 1e-6 <= hx <= px1 + 1e-6 and py0 - 1e-6 <= hy <= py1 + 1e-6:
                inside = True
        assert inside


def test_too_steep_is_rejected():
    with pytest.raises(DesignError):
        build_design(RampParams(length=900, height=1000))


@pytest.mark.parametrize("kw", [
    dict(length=600, height=200, width=150, landing_length=100, thickness=9, dado_depth=4),
    dict(length=2400, height=1000, width=800, landing_length=800, thickness=30),
    dict(side_lip=40, include_base=False, dado_depth=0),
])
def test_extremes_build(kw):
    d = build_design(RampParams(**kw))
    assert d.flats and d.screw_count > 0
