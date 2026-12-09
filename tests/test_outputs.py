import importlib.util
import zipfile

import ezdxf
import numpy as np
import pytest
import rhino3dm

from ramp.export import export_all, prepare
from ramp.mesh import mesh_volume, prism_mesh
from ramp.params import RampParams
from ramp.rhino import write_3dm

VARIANTS = [{}, dict(front_flat=0, top_flat=0, opening_side="both", side_lip=0),
            dict(front_length=1000, front_flat=400, placement={"A": [-1400, -800, 90], "BC": [-800, 300, 0]}),
            dict(tread="none", side_thickness=26, deck_thickness=26, panel_thickness=26, hook_plates=False, foot_pads=False),
            dict(height=1000, lower_height=500, width=800, front_length=1500, rear_length=1500, side_thickness=12,
                 deck_thickness=9, panel_thickness=6)]
HAS_OCC = importlib.util.find_spec("build123d") is not None


@pytest.mark.parametrize("kw", VARIANTS)
def test_meshes_are_closed_and_match_volume(kw):
    _, parts, _, _ = prepare(RampParams(**kw))
    for pt in parts:
        # tiny cylinders lose area to the 0.1 mm facet tolerance (pads ~2.5%, Ø3 screws up to ~15%);
        # panels must match to 0.2%
        rel = 0.2 if pt.material == "screw" else (3e-2 if pt.material in ("dowel", "pad") else 2e-3)
        assert mesh_volume(*pt.mesh()) == pytest.approx(pt.volume, rel=rel), pt.code


@pytest.mark.skipif(not HAS_OCC, reason="OpenCascade (dev only) not installed")
@pytest.mark.parametrize("kw", VARIANTS)
def test_step_is_valid_and_parts_do_not_overlap(kw, tmp_path):
    """Exact check: re-open our STEP in OpenCascade, every solid valid, no two parts overlapping."""
    from build123d import import_step

    from ramp.step_writer import write_step
    _, parts, _, _ = prepare(RampParams(**kw))
    path = tmp_path / "t.step"
    write_step(parts, path)
    solids = import_step(path).solids()
    owners = [pt.code for pt in parts for _ in pt.prisms]
    mats = [pt.material for pt in parts for _ in pt.prisms]
    expected = [pr.volume for pt in parts for pr in pt.prisms]
    assert len(solids) == len(expected)
    for s, v in zip(solids, expected):
        assert s.is_valid
        assert s.volume == pytest.approx(v, rel=1e-3)
    boxes = [s.bounding_box() for s in solids]
    for i in range(len(solids)):
        for j in range(i + 1, len(solids)):
            if owners[i] == owners[j] or "screw" in (mats[i], mats[j]):
                continue                     # screws cut their own way into the wood: they overlap on purpose
            a, b = boxes[i], boxes[j]
            if (a.min.X > b.max.X - 1e-3 or b.min.X > a.max.X - 1e-3 or a.min.Y > b.max.Y - 1e-3 or
                    b.min.Y > a.max.Y - 1e-3 or a.min.Z > b.max.Z - 1e-3 or b.min.Z > a.max.Z - 1e-3):
                continue
            r = solids[i] & solids[j]
            assert r is None or r.volume < 0.5, (owners[i], owners[j])


def test_rhino_file_has_every_solid_in_place(tmp_path):
    """Every extrusion valid, solid and exactly where the mesh is (catches misplaced holes)."""
    _, parts, _, _ = prepare(RampParams())
    path = tmp_path / "t.3dm"
    write_3dm(parts, path)
    objs = list(rhino3dm.File3dm.Read(str(path)).Objects)
    prisms = [pr for pt in parts for pr in pt.prisms]
    assert len(objs) == len(prisms)
    for o, pr in zip(objs, prisms):
        g = o.Geometry
        assert g.IsValid and g.IsSolid
        bb = g.GetBoundingBox()
        v, _ = prism_mesh(pr)
        got = np.array([bb.Min.X, bb.Min.Y, bb.Min.Z, bb.Max.X, bb.Max.Y, bb.Max.Z])
        assert np.abs(got - np.r_[v.min(0), v.max(0)]).max() < 0.6, o.Attributes.Name


def test_bom_counts():
    design, _, _, bom = prepare(RampParams())
    assert len([ln for ln in bom.lines if ln.category == "Panel"]) == 19
    by_code = {ln.part_no: ln for ln in bom.lines}
    assert "H1" not in by_code                                      # no pins any more
    assert by_code["H2"].qty == 2                                   # hook plate pairs
    assert by_code["H4"].qty == 12                                  # pads under all 3 blocks
    screws = sum(ln.qty for ln in bom.lines if ln.part_no.startswith("S"))
    assert screws == sum(f.qty for f in design.fasteners if "screw" in f.fastener.lower()) > 100
    assert by_code["T3"].unit == "m²" and by_code["T3"].qty > 0.5   # carpet to order
    assert "Weight A / B / C (kg)" in bom.summary


def test_nesting_keeps_grain_and_does_not_overlap():
    design, _, nesting, _ = prepare(RampParams())
    assert not nesting.unplaced
    assert sorted(nesting.by_thickness()) == [9, 12, 15]            # one stack of stock per thickness
    for pl in nesting.placements:
        assert pl.part.thickness == nesting.thickness[pl.sheet]
    assert not any(pl.rotated for pl in nesting.placements)          # grain stays along the stock length
    p = design.params
    rects = []
    for pl in nesting.placements:
        w, h = pl.part.size
        assert pl.x >= p.sheet_margin - 1e-6 and pl.y >= p.sheet_margin - 1e-6
        assert pl.x + w <= p.sheet_length - p.sheet_margin + 1e-6
        assert pl.y + h <= p.sheet_width - p.sheet_margin + 1e-6
        rects.append((pl.sheet, pl.x, pl.y, w, h))
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if a[0] == b[0]:
                assert not (a[1] < b[1] + b[3] and b[1] < a[1] + a[3] and a[2] < b[2] + b[4] and b[2] < a[2] + a[4])


@pytest.mark.slow
@pytest.mark.parametrize("kw", [{}, VARIANTS[2], VARIANTS[3]])
def test_full_export(kw, tmp_path):
    res = export_all(RampParams(**kw), tmp_path)
    names = zipfile.ZipFile(res.zip_path).namelist()
    for required in ["3d/ramp_assembly.step", "3d/ramp_assembly.3dm", "3d/ramp_assembly.glb", "3d/ramp_assembly.stl",
                     "bom/bom.xlsx", "bom/bom.csv", "drawings/drawing_set_A3.pdf", "3d/ramp_with_bed.glb", "drawings/assembly_A3.dxf",
                     "cnc/A2_slope_board_a.dxf", "cnc/B2_lid_b.dxf", "cnc/nesting_sheet_01.dxf", "params.json"]:
        assert required in names, required
    assert res.zip_path.stat().st_size < 4_000_000            # Vercel responses are limited to 4.5 MB
    for f in res.files:
        if f.suffix == ".dxf":
            assert not ezdxf.readfile(f).audit().has_errors, f


def test_text_renders_without_system_fonts(tmp_path):
    """Servers like Vercel have no system fonts; drawings must still have readable text."""
    from ezdxf.fonts import fonts as ezfonts

    from ramp.drawings import parts_list_sheet, render_pdf
    ezfonts.font_manager.clear()
    design, _, _, bom = prepare(RampParams())
    render_pdf([parts_list_sheet(design, bom, 1, 1)], tmp_path / "t.pdf")
    assert ezfonts.font_manager.fallback_font_name() == "DejaVuSans.ttf"
