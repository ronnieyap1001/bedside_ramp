import math

import numpy as np
import pytest

from ramp.geometry import DesignError, build_design
from ramp.params import NOSE, RampParams


def _solid(design, code):
    return next(pn.solid for pn in design.panels if pn.flat.code == code)


def _flat(design, code):
    return next(pn.flat for pn in design.panels if pn.flat.code == code)


def _zmax(solid):
    v, _ = solid.mesh()
    return v[:, 2].max()


def test_heights_flush_and_footprint_exact():
    p = RampParams()
    d = build_design(p)
    h1 = p.lower_height
    assert _zmax(_solid(d, "A3")) == pytest.approx(h1)          # front landing
    assert _zmax(_solid(d, "B2")) == pytest.approx(h1)          # box lid: flush with the landing
    assert _zmax(_solid(d, "C3")) == pytest.approx(p.height)    # top landing at bed height
    wood = np.vstack([s.mesh()[0] for s in d.solids if s.material == "wood"])
    assert wood[:, 0].min() == pytest.approx(0, abs=1e-6)
    assert wood[:, 0].max() == pytest.approx(p.front_length + p.rear_length)
    assert wood[:, 1].min() == pytest.approx(0, abs=1e-6)
    assert wood[:, 1].max() == pytest.approx(p.width)
    assert wood[:, 2].min() == pytest.approx(0, abs=1e-6)


def test_slope_angles_follow_the_parameters():
    p = RampParams()
    d = build_design(p).derived
    assert d.front.angle_deg == pytest.approx(math.degrees(math.atan2(p.lower_height - NOSE,
                                                                       p.front_length - p.front_flat)))
    assert d.top.angle_deg == pytest.approx(math.degrees(math.atan2(p.height - p.lower_height - NOSE,
                                                                     p.rear_length - p.top_flat)))


def test_triangle_mode():
    p = RampParams(front_flat=0, top_flat=0)
    d = build_design(p)
    codes = {pn.flat.code for pn in d.panels}
    assert "A3" not in codes and "C3" not in codes
    assert _zmax(_solid(d, "A2")) == pytest.approx(p.lower_height)
    assert _zmax(_solid(d, "C2")) == pytest.approx(p.height)
    assert d.derived.front.triangle and d.derived.top.triangle


@pytest.mark.parametrize("kw", [dict(front_flat=20), dict(top_flat=40)])
def test_flat_between_zero_and_three_boards_is_rejected(kw):
    with pytest.raises(DesignError):
        build_design(RampParams(**kw))


@pytest.mark.parametrize("kw", [dict(front_length=300, front_flat=0, lower_height=600, height=900),
                                dict(height=400, lower_height=300)])
def test_impossible_designs_are_rejected(kw):
    with pytest.raises(DesignError):
        build_design(RampParams(**kw))


def test_pins_line_up_with_the_base_holes():
    d = build_design(RampParams())
    pins = next(s for s in d.trims if s.code == "D-B")
    pin_xy = sorted((round(c[0], 3), round(c[1], 3)) for c in
                    (pr.frame.to_world([[(pr.outer[0][0] + pr.outer[1][0]) / 2, pr.outer[0][1], 0]])[0]
                     for pr in pins.prisms))
    base = _solid(d, "C5").prisms[0]
    hole_xy = sorted((round(c[0], 3), round(c[1], 3)) for c in
                     (base.frame.to_world([[(h[0][0] + h[1][0]) / 2, h[0][1], 0]])[0] for h in base.holes))
    assert len(pin_xy) == 4 and pin_xy == hole_xy


def test_hook_plate_recesses_face_to_face():
    d = build_design(RampParams())

    def recess_centres(code):
        prisms = _solid(d, code).prisms
        thin = min(prisms, key=lambda pr: pr.w1 - pr.w0)       # the 2.5 mm layer with the recesses
        return sorted((round(np.mean([q[0] for q in h]), 2), round(np.mean([q[1] for q in h]), 2)) for h in thin.holes)

    a, b = recess_centres("A4"), recess_centres("B4")
    assert len(a) == 2 and a == b


@pytest.mark.parametrize("side,expect", [("right", {"R"}), ("left", {"L"}), ("both", {"R", "L"}), ("none", set())])
def test_opening_sides(side, expect):
    d = build_design(RampParams(opening_side=side))
    for block in "ABC":
        got = {hand for hand in "RL" if _flat(d, f"{block}1-{hand}").cutouts}
        assert got == expect


def test_tread_strips_and_grain():
    p = RampParams()
    d = build_design(p)
    strips = next(h for h in d.hardware if h.code == "T1")
    assert strips.qty == d.tread_pieces > 0
    assert strips.length == pytest.approx(d.derived.span)
    assert all(f.grain == "x" for f in d.flats)
    assert len(d.flats) == 18


@pytest.mark.parametrize("kw", [
    dict(height=300, lower_height=150, width=250, front_length=300, rear_length=300, front_flat=0, top_flat=0,
         thickness=15, opening_margin=15, opening_radius=0),
    dict(height=1000, lower_height=500, width=800, front_length=1500, rear_length=1500, front_flat=600,
         top_flat=600, thickness=26, side_lip=50),
    dict(tread="grooves", tread_width=10, tread_pitch=35), dict(tread="wooden cleats", tread_depth=8),
    dict(tread="none", hook_plates=False, foot_pads=False), dict(thickness=20, species="Teak"),
])
def test_extremes_and_options_build(kw):
    d = build_design(RampParams(**kw))
    assert d.flats and all(s.volume > 0 for s in d.solids)
