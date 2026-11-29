import zipfile

import ezdxf
import pytest
from build123d import import_step

from ramp.bom import build_bom
from ramp.cnc import nest
from ramp.export import export_all, prepare
from ramp.params import RampParams


def test_no_interference_between_parts():
    _, parts, _, _ = prepare(RampParams())
    for i in range(len(parts)):
        for j in range(i + 1, len(parts)):
            r = parts[i].solid & parts[j].solid
            assert r is None or r.volume < 0.5, (parts[i].code, parts[j].code)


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
    for required in ["3d/ramp_assembly.step", "3d/ramp_assembly.glb", "bom/bom.xlsx", "bom/bom.csv",
                     "drawings/drawing_set_A3.pdf", "drawings/assembly_A3.dxf", "cnc/P2_deck.dxf",
                     "cnc/nesting_sheet_01.dxf", "params.json"]:
        assert required in names
    for f in res.files:
        if f.suffix == ".dxf":
            assert not ezdxf.readfile(f).audit().has_errors, f
    step = import_step(res.folder / "3d" / "ramp_assembly.step")
    ply = sum(s.volume for s in step.solids())
    assert ply > 0
