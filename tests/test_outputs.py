import importlib.util
import zipfile

import ezdxf
import pytest
import rhino3dm
from shapely.geometry import Polygon

from ramp.export import export_all, prepare
from ramp.mesh import loop_points, mesh_volume
from ramp.params import RampParams

VARIANTS = [{}, dict(side_lip=40, include_base=False, window="left"), dict(dado_depth=0, width=400)]


def _region(pr):
    poly = Polygon(loop_points(pr.outer))
    for h in pr.holes:
        poly = poly.difference(Polygon(loop_points(h)))
    return poly


@pytest.mark.parametrize("kw", VARIANTS)
def test_no_interference_between_parts(kw):
    _, parts, _, _ = prepare(RampParams(**kw))
    items = [(pt.code, pr, _region(pr)) for pt in parts for pr in pt.prisms]
    for i, (ca, a, ra) in enumerate(items):
        for cb, b, rb in items[i + 1:]:
            if ca == cb:
                continue
            dy = min(a.y1, b.y1) - max(a.y0, b.y0)
            if dy > 1e-6:
                assert ra.intersection(rb).area * dy < 0.5, (ca, cb)


@pytest.mark.parametrize("kw", VARIANTS)
def test_meshes_are_closed_and_match_volume(kw):
    _, parts, _, _ = prepare(RampParams(**kw))
    for pt in parts:
        assert mesh_volume(*pt.mesh()) == pytest.approx(pt.volume, rel=2e-3), pt.code


def test_side_panel_volume_matches_flat_part():
    design, parts, _, _ = prepare(RampParams())
    p = design.params
    side = next(pt for pt in parts if pt.code == "P1-R")
    flat = next(f for f in design.flats if f.code == "P1-R")
    pockets = sum(Polygon(pk).area for pk in flat.pockets)          # pockets do not overlap
    holes_in_pockets = len(flat.holes) * 3.14159 * (p.screw_hole_dia / 2) ** 2 * p.dado_depth
    expected = flat.area_m2 * 1e6 * p.thickness - len(flat.holes) * 3.14159 * (p.screw_hole_dia / 2) ** 2 * p.thickness \
        - pockets * p.dado_depth + holes_in_pockets
    assert side.volume == pytest.approx(expected, rel=3e-3)


def test_bom_counts():
    design, _, nesting, bom = prepare(RampParams())
    panels = [ln for ln in bom.lines if ln.category == "Panel"]
    assert len(panels) == 6
    cleat = next(ln for ln in bom.lines if ln.part_no == "C1")
    assert cleat.qty == design.cleat_count
    screws = next(ln for ln in bom.lines if ln.part_no == "H1")
    assert screws.qty == design.screw_count == 2 * len(design.sides[0].holes)


def test_nesting_places_everything_without_overlap():
    design, _, nesting, _ = prepare(RampParams())
    assert not nesting.unplaced
    p = design.params
    rects = []
    for pl in nesting.placements:
        w, h = pl.part.size
        if pl.rotated:
            w, h = h, w
        assert pl.x >= p.sheet_margin - 1e-6 and pl.y >= p.sheet_margin - 1e-6
        assert pl.x + w <= p.sheet_length - p.sheet_margin + 1e-6
        assert pl.y + h <= p.sheet_width - p.sheet_margin + 1e-6
        rects.append((pl.sheet, pl.x, pl.y, w, h))
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if a[0] != b[0]:
                continue
            overlap = a[1] < b[1] + b[3] and b[1] < a[1] + a[3] and a[2] < b[2] + b[4] and b[2] < a[2] + a[4]
            assert not overlap


@pytest.mark.slow
def test_full_export(tmp_path):
    res = export_all(RampParams(width=400), tmp_path)
    names = zipfile.ZipFile(res.zip_path).namelist()
    for required in ["3d/ramp_assembly.step", "3d/ramp_assembly.3dm", "3d/ramp_assembly.glb", "3d/ramp_assembly.stl",
                     "bom/bom.xlsx", "bom/bom.csv", "drawings/drawing_set_A3.pdf", "drawings/assembly_A3.dxf",
                     "cnc/P2_deck.dxf", "cnc/nesting_sheet_01.dxf", "params.json"]:
        assert required in names
    # Vercel responses are limited to 4.5 MB
    assert res.zip_path.stat().st_size < 4_000_000
    for f in res.files:
        if f.suffix == ".dxf":
            assert not ezdxf.readfile(f).audit().has_errors, f
    model = rhino3dm.File3dm.Read(str(res.folder / "3d" / "ramp_assembly.3dm"))
    objs = list(model.Objects)
    assert len(objs) == sum(len(pt.prisms) for pt in prepare(RampParams(width=400))[1])
    assert all(o.Geometry.IsSolid for o in objs)


@pytest.mark.skipif(importlib.util.find_spec("build123d") is None, reason="OpenCascade (dev only) not installed")
def test_step_reimports_as_valid_solids(tmp_path):
    from build123d import import_step

    from ramp.step_writer import write_step
    for kw in VARIANTS:
        _, parts, _, _ = prepare(RampParams(**kw))
        path = tmp_path / "t.step"
        write_step(parts, path)
        solids = import_step(path).solids()
        expected = [pr.volume for pt in parts for pr in pt.prisms]
        assert len(solids) == len(expected)
        for s, v in zip(solids, expected):
            assert s.is_valid
            assert s.volume == pytest.approx(v, rel=1e-3)


def test_text_renders_without_system_fonts(tmp_path):
    """Servers like Vercel have no system fonts; drawings must still have readable text."""
    from ezdxf.fonts import fonts as ezfonts

    from ramp.drawings import iso_sheet, render_pdf
    ezfonts.font_manager.clear()
    design, parts, _, bom = prepare(RampParams())
    render_pdf([iso_sheet(design, parts, bom, 1, 1)], tmp_path / "t.pdf")
    assert ezfonts.font_manager.fallback_font_name() == "DejaVuSans.ttf"
