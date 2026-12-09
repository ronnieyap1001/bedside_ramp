import math

import numpy as np
import pytest

from ramp.geom2d import loop_area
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
    assert _zmax(_solid(d, "B6")) == pytest.approx(h1 + d.derived.stop_height)  # stopper cleat on the lid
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
    assert d.top.angle_deg == pytest.approx(math.degrees(math.atan2(p.height - p.lower_height - d.pad - NOSE,
                                                                     p.rear_length - p.top_flat)))


def test_triangle_mode():
    p = RampParams(front_flat=0, top_flat=0)
    d = build_design(p)
    codes = {pn.flat.code for pn in d.panels}
    assert "A3" not in codes and "C3" not in codes
    assert _zmax(_solid(d, "A2")) == pytest.approx(p.lower_height)
    assert _zmax(_solid(d, "C2")) == pytest.approx(p.height)
    assert d.derived.front.triangle and d.derived.top.triangle


@pytest.mark.parametrize("kw", [dict(front_flat=20), dict(top_flat=30)])
def test_flat_between_zero_and_three_boards_is_rejected(kw):
    with pytest.raises(DesignError):
        build_design(RampParams(**kw))


@pytest.mark.parametrize("kw", [dict(front_length=300, front_flat=0, lower_height=600, height=900),
                                dict(height=400, lower_height=300)])
def test_impossible_designs_are_rejected(kw):
    with pytest.raises(DesignError):
        build_design(RampParams(**kw))


def test_top_block_stands_on_pads_and_stopper_locks_it():
    p = RampParams()
    d = build_design(p)
    pads = next(s for s in d.trims if s.code == "F-C")
    v, _ = pads.mesh()
    assert v[:, 2].min() == pytest.approx(p.lower_height)          # C's pads stand on B's lid
    assert len(pads.prisms) == 4
    cv, _ = _solid(d, "B6").mesh()
    bottom, back = _solid(d, "C5").mesh()[0], _solid(d, "C4").mesh()[0]
    # the cleat sits between C's bottom and C's back panel, with clearance, and reaches above their lower edges
    assert bottom[:, 0].max() < cv[:, 0].min() < cv[:, 0].max() < back[:, 0].min()
    assert cv[:, 2].max() > bottom[:, 2].min() + 5 and cv[:, 2].max() > back[:, 2].min() + 5
    assert not any(s.code == "D-B" for s in d.trims)               # no more pins
    assert sum(h.qty for h in d.hardware if h.code == "H4") == 12


def test_handholds_front_and_rear_of_every_block():
    d = build_design(RampParams())                                 # opening on the right side
    for code in ("A4", "B4", "B5", "C4"):                          # end panels: one slot each
        assert len(_flat(d, code).cutouts) == 1, code
    for block in "AC":                                             # wedge fronts: slot in the left side panel
        assert len(_flat(d, f"{block}1-L").cutouts) == 1
        assert len(_flat(d, f"{block}1-R").cutouts) == 1           # the cabinet opening is the grip
    d = build_design(RampParams(handholds=False))
    assert not any(_flat(d, c).cutouts for c in ("A4", "B4", "B5", "C4", "A1-L", "C1-L"))


def test_three_thicknesses_and_lighter_blocks():
    heavy = build_design(RampParams(species="Oak", side_thickness=18, deck_thickness=18, panel_thickness=18))
    light = build_design(RampParams())
    th = {f.code: f.thickness for f in light.flats}
    assert th["A1-R"] == 15 and th["A2"] == 12 and th["C3"] == 12 and th["B2"] == 9 and th["B6"] == 9
    assert all(b.weight_kg < 4.0 for b in light.blocks)
    assert all(h.weight_kg > 2.5 * l_.weight_kg for h, l_ in zip(heavy.blocks, light.blocks))


def test_legacy_params_still_load():
    p = RampParams(**{"thickness": 18, "tread": "rubber strips", "tread_pitch": 50})
    assert (p.side_thickness, p.deck_thickness, p.panel_thickness, p.tread) == (18, 18, 18, "carpet")


def test_hook_plate_recesses_face_to_face():
    d = build_design(RampParams())

    def recess_centres(code):
        prisms = _solid(d, code).prisms
        thin = min(prisms, key=lambda pr: pr.w1 - pr.w0)       # the 2.5 mm layer with the recesses
        recs = [h for h in thin.holes if max(q[0] for q in h) - min(q[0] for q in h) < 60]   # not the hand-hold
        return sorted((round(np.mean([q[0] for q in h]), 2), round(np.mean([q[1] for q in h]), 2)) for h in recs)

    a, b = recess_centres("A4"), recess_centres("B4")
    assert len(a) == 2 and a == b


@pytest.mark.parametrize("side,expect", [("right", {"R"}), ("left", {"L"}), ("both", {"R", "L"}), ("none", set())])
def test_opening_sides(side, expect):
    d = build_design(RampParams(opening_side=side))
    for block in "ABC":
        got = {hand for hand in "RL" if any(abs(loop_area(c)) > 20000 for c in _flat(d, f"{block}1-{hand}").cutouts)}
        assert got == expect


def test_carpet_and_grain():
    p = RampParams()
    d = build_design(p)
    pieces = [h for h in d.hardware if h.code in ("T1", "T2")]
    assert len(pieces) == d.tread_pieces == 2
    carpet = next(s for s in d.trims if s.code == "T-C")
    v, _ = carpet.mesh()
    assert v[:, 2].max() == pytest.approx(p.height + p.carpet_thickness, abs=0.1)   # landing + carpet
    assert v[:, 1].min() > p.side_thickness and v[:, 1].max() < p.width - p.side_thickness
    assert all(f.grain == "x" for f in d.flats)
    assert len(d.flats) == 19
    assert not build_design(RampParams(tread="none")).tread_pieces


@pytest.mark.parametrize("kw", [
    dict(height=310, lower_height=150, width=250, front_length=300, rear_length=300, front_flat=0, top_flat=0,
         side_thickness=12, deck_thickness=9, panel_thickness=6, opening_margin=15, opening_radius=0),
    dict(height=1000, lower_height=500, width=800, front_length=1500, rear_length=1500, front_flat=600,
         top_flat=600, side_thickness=30, deck_thickness=26, panel_thickness=22, side_lip=50),
    dict(carpet_thickness=10, side_lip=20), dict(opening_side="none"), dict(opening_side="both", top_flat=0),
    dict(tread="none", hook_plates=False, foot_pads=False, handholds=False),
    dict(side_thickness=20, deck_thickness=20, panel_thickness=20, species="Teak"),
])
def test_extremes_and_options_build(kw):
    d = build_design(RampParams(**kw))
    assert d.flats and all(s.volume > 0 for s in d.solids)


def test_fasteners_every_housing_is_screwed():
    d = build_design(RampParams())
    sched = d.fasteners
    for block, cross in (("A", "2345"), ("B", "2345"), ("C", "2345")):
        for hand in "RL":
            for c in cross:
                assert any(f.joint.startswith(f"{block}1-{hand}") and f"→ {block}{c}" in f.joint for f in sched), \
                    (block, hand, c)
    # every screw has a clearance hole in its side panel
    holes = sum(len(_flat(d, f"{b}1-{h}").holes) for b in "ABC" for h in "RL")
    assert holes == sum(f.qty for f in sched if f.joint[2:4] == "-R" or f.joint[2:4] == "-L")
    assert not build_design(RampParams(joint_screws=False)).flats[0].holes


def test_minimum_width_200_builds():
    d = build_design(RampParams(width=200))
    assert d.derived.inner_width == 200 - 2 * 15


def test_default_placement_is_straight_end_on_to_the_bed():
    from ramp.layout import arranged, footprints, placement_check
    p = RampParams()
    LA, LB, W = p.front_length, p.rear_length, p.width
    fp = footprints(p)
    assert fp["A"] == pytest.approx((-(LA + LB), 300, -LB, 300 + W))
    assert fp["BC"] == pytest.approx((-LB, 300, 0, 300 + W))
    fit = placement_check(p)
    assert not fit.issues and not fit.notes                    # landing at the bed, A hooked onto B
    d = build_design(p)
    parts = {s.code: s for s in arranged(d.solids, p)}
    a, b = parts["HP-A"].mesh()[0], parts["HP-B"].mesh()[0]
    assert a[:, 0].max() == pytest.approx(b[:, 0].min() - 0.2, abs=1e-6)   # plate halves face to face


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_grid_placement_turns_and_moves_units(turn):
    from ramp.layout import arranged, footprints, placement_check
    p = RampParams(placement={"A": [-1500, -900, turn], "BC": [-700, 300, 0]})
    LA, W = p.front_length, p.width
    d = build_design(p)
    va = np.vstack([s.mesh()[0] for s in arranged(d.solids, p) if s.block == "A" and s.material == "wood"])
    dx, dy = (W, LA) if turn % 180 else (LA, W)
    assert va[:, 0].min() == pytest.approx(-1500, abs=1e-6) and va[:, 0].max() == pytest.approx(-1500 + dx, abs=1e-6)
    assert va[:, 1].min() == pytest.approx(-900, abs=1e-6) and va[:, 1].max() == pytest.approx(-900 + dy, abs=1e-6)
    assert footprints(p)["A"] == pytest.approx((-1500, -900, -1500 + dx, -900 + dy))
    fit = placement_check(p)
    assert fit.notes and "hook plates" in fit.notes[0]         # A stands on its own


def test_placement_checks_overlaps_and_landing():
    from ramp.layout import placement_check
    fit = placement_check(RampParams(placement={"BC": [-100, 300, 0]}))
    assert any("overlaps the bed" in i for i in fit.issues)
    LB = RampParams().rear_length
    fit = placement_check(RampParams(placement={"BC": [-LB - 200, 300, 0]}))
    assert any("A and B + C overlap" in i for i in fit.issues) and any("top landing" in i for i in fit.issues)
    fit = placement_check(RampParams(placement={"BC": [-1200, 300, 0], "A": [-3000, 300, 0]}))
    assert any("top landing" in i for i in fit.issues)
    # nonsense entries are ignored; turns snap to 90°
    from ramp.layout import placement
    pl = placement(RampParams(placement={"A": [0, 0, 95], "X": [1, 2, 3], "BC": [1, 2]}))
    assert pl["A"] == [0, 0, 90] and pl["BC"] == [-RampParams().rear_length, 300, 0]


def test_old_arrangement_settings_still_load():
    p = RampParams(layout="L", bed_side="right", bed_edge="foot", foot_clearance=200)
    assert p.placement is None and p.config_id() == RampParams().config_id()


def test_size_calculator():
    from ramp.layout import suggest
    p = RampParams(bed_height=610, bed_length=2000)
    r = suggest(p, "medium (10-25 kg)")
    q = RampParams(**{**p.model_dump(), **r["params"]})
    d = build_design(q)
    assert abs(d.derived.finished_height - 610) <= 5
    assert max(r["slopes"]) <= 22.5
    assert r["overall_length"] == q.front_length + q.rear_length
    assert any("turn A 90°" in n for n in r["notes"])            # 2.1 m straight along a 2 m bed side
    small = suggest(p, "small (under 10 kg)", max_slope=30)
    assert small["overall_length"] < r["overall_length"]


def test_bed_settings_do_not_change_the_config_id():
    assert RampParams().config_id() == RampParams(bed_width=900, bed_frame_color="#000000").config_id()
    assert RampParams().config_id() == RampParams(placement={"A": [0, 0, 90]}).config_id()
    assert RampParams().config_id() != RampParams(width=500).config_id()
