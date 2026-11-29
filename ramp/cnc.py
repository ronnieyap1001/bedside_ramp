"""CNC cut files (DXF, 1:1 mm) and sheet nesting.

Layer convention (tell your CNC shop, it is also written in each file's header note):
    CUT_OUTSIDE        through cut, cutter outside the line (part profile)
    CUT_INSIDE         through cut, cutter inside the line (windows)
    POCKET_<d>MM       pocket <d> mm deep from the top face (dados)
    DRILL_<d>MM        drill through, diameter <d>
    LABEL_NOCUT        part number, for reference / light engrave only
    SHEET_NOCUT        stock sheet outline (nesting files only)
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import ezdxf

from .geometry import Design, FlatPart, Pt

LAYERS = {
    "CUT_OUTSIDE": 1,
    "CUT_INSIDE": 5,
    "LABEL_NOCUT": 8,
    "SHEET_NOCUT": 9,
}


def _new_doc() -> ezdxf.document.Drawing:
    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    doc.header["$MEASUREMENT"] = 1
    for name, color in LAYERS.items():
        doc.layers.add(name, color=color)
    return doc


def _ensure_layer(doc, name: str, color: int) -> str:
    if name not in doc.layers:
        doc.layers.add(name, color=color)
    return name


# --- transforms ---------------------------------------------------------

@dataclass
class Placement:
    part: FlatPart
    index: int          # copy number (for qty > 1)
    sheet: int
    x: float
    y: float
    rotated: bool


def _tf(pt, pl: Placement | None, h: float) -> Pt:
    x, y = pt[0], pt[1]
    if pl is None:
        return x, y
    if pl.rotated:  # 90° CCW, shifted back into positive quadrant
        x, y = h - y, x
    return x + pl.x, y + pl.y


def draw_part(msp, part: FlatPart, pl: Placement | None = None, label: bool = True) -> None:
    doc = msp.doc
    _, h = part.size

    def tf(p):
        return _tf(p, pl, h)

    msp.add_lwpolyline([tf(p) for p in part.outline], close=True, dxfattribs={"layer": "CUT_OUTSIDE"})
    for c in part.cutouts:
        pts = [(*tf(q), q[2]) for q in c]
        msp.add_lwpolyline(pts, format="xyb", close=True, dxfattribs={"layer": "CUT_INSIDE"})
    if part.pockets:
        lay = _ensure_layer(doc, f"POCKET_{part.pocket_depth:g}MM", 3)
        for pk in part.pockets:
            msp.add_lwpolyline([tf(q) for q in pk], close=True, dxfattribs={"layer": lay})
    for hx, hy, dia in part.holes:
        lay = _ensure_layer(doc, f"DRILL_{dia:g}MM", 6)
        msp.add_circle(tf((hx, hy)), dia / 2, dxfattribs={"layer": lay})
    if label:
        cx, cy, size = _label_spot(part)
        txt = part.code if pl is None or part.qty == 1 else f"{part.code}#{pl.index + 1}"
        t = msp.add_text(txt, height=size, dxfattribs={"layer": "LABEL_NOCUT", "rotation": 90 if (pl and pl.rotated) else 0})
        t.set_placement(tf((cx, cy)), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)


def _label_spot(part: FlatPart) -> tuple[float, float, float]:
    """A point inside solid material, clear of pockets and windows, plus a text height."""
    w, h = part.size
    if part.pockets or part.cutouts:
        # side panel: strip between the floor dado and the window
        t = part.thickness
        band = h * 0.1 if not part.cutouts else min(p[1] for c in part.cutouts for p in c) - t
        return w * 0.6, t + band / 2, max(5.0, min(12.0, band * 0.6))
    return w / 2, h / 2, max(5.0, min(25.0, h * 0.12))


def write_part_dxf(part: FlatPart, path: Path, design: Design) -> None:
    doc = _new_doc()
    msp = doc.modelspace()
    draw_part(msp, part)
    _note(doc, design, f"{part.code} {part.name} | {part.thickness:g} mm {part.material} | qty {part.qty}")
    doc.saveas(path)


def _note(doc, design: Design, title: str) -> None:
    doc.header["$PROJECTNAME"] = design.params.project_name[:60]
    doc.set_modelspace_vport(height=2000)
    # Human-readable notes stored as DXF custom properties (File > Properties in most CAD apps)
    cv = doc.header.custom_vars
    cv.append("Part", title[:250])
    cv.append("Config", f"{design.params.config_id()} rev {design.params.revision}")
    cv.append("Units", "mm, 1:1")
    cv.append("Layers", "CUT_OUTSIDE=profile, CUT_INSIDE=window, POCKET_xMM=pocket x mm deep from top face, "
                        "DRILL_xMM=through hole dia x, *_NOCUT=reference only")


# --- nesting (MaxRects, best short side fit, 90° rotation allowed) ------

@dataclass
class _Rect:
    x: float
    y: float
    w: float
    h: float


class _MaxRects:
    def __init__(self, w: float, h: float):
        self.w, self.h = w, h
        self.free = [_Rect(0, 0, w, h)]

    def insert(self, w: float, h: float) -> tuple[float, float, bool] | None:
        best = None
        for fr in self.free:
            for rw, rh, rot in ((w, h, False), (h, w, True)):
                if rw <= fr.w + 1e-6 and rh <= fr.h + 1e-6:
                    short = min(fr.w - rw, fr.h - rh)
                    long = max(fr.w - rw, fr.h - rh)
                    key = (short, long)
                    if best is None or key < best[0]:
                        best = (key, fr.x, fr.y, rw, rh, rot)
        if best is None:
            return None
        _, x, y, rw, rh, rot = best
        self._split(_Rect(x, y, rw, rh))
        return x, y, rot

    def _split(self, used: _Rect) -> None:
        new = []
        for fr in self.free:
            if (used.x >= fr.x + fr.w or used.x + used.w <= fr.x or
                    used.y >= fr.y + fr.h or used.y + used.h <= fr.y):
                new.append(fr)
                continue
            if used.x > fr.x:
                new.append(_Rect(fr.x, fr.y, used.x - fr.x, fr.h))
            if used.x + used.w < fr.x + fr.w:
                new.append(_Rect(used.x + used.w, fr.y, fr.x + fr.w - used.x - used.w, fr.h))
            if used.y > fr.y:
                new.append(_Rect(fr.x, fr.y, fr.w, used.y - fr.y))
            if used.y + used.h < fr.y + fr.h:
                new.append(_Rect(fr.x, used.y + used.h, fr.w, fr.y + fr.h - used.y - used.h))
        # prune contained rectangles
        pruned = []
        for i, a in enumerate(new):
            if a.w <= 1e-6 or a.h <= 1e-6:
                continue
            contained = False
            for j, b in enumerate(new):
                if i != j and a.x >= b.x and a.y >= b.y and a.x + a.w <= b.x + b.w and a.y + a.h <= b.y + b.h:
                    if (a.x, a.y, a.w, a.h) != (b.x, b.y, b.w, b.h) or i > j:
                        contained = True
                        break
            if not contained:
                pruned.append(a)
        self.free = pruned


@dataclass
class Nesting:
    sheets: int
    placements: list[Placement]
    utilisation: float      # 0..1 of sheet area used by parts
    unplaced: list[str]


def nest(design: Design) -> Nesting:
    p = design.params
    g, m = p.part_gap, p.sheet_margin
    W = p.sheet_length - 2 * m + g
    H = p.sheet_width - 2 * m + g
    items = []
    for part in design.flats:
        for i in range(part.qty):
            w, h = part.size
            items.append((part, i, w, h))
    items.sort(key=lambda it: max(it[2], it[3]) * min(it[2], it[3]), reverse=True)

    bins: list[_MaxRects] = []
    placements: list[Placement] = []
    unplaced: list[str] = []
    for part, i, w, h in items:
        placed = False
        for si, b in enumerate(bins):
            r = b.insert(w + g, h + g)
            if r:
                placements.append(Placement(part, i, si, r[0] + m, r[1] + m, r[2]))
                placed = True
                break
        if not placed:
            b = _MaxRects(W, H)
            r = b.insert(w + g, h + g)
            if r is None:
                unplaced.append(part.code)
                continue
            bins.append(b)
            placements.append(Placement(part, i, len(bins) - 1, r[0] + m, r[1] + m, r[2]))
    used = sum(pl.part.area_m2 for pl in placements) * 1e6
    util = used / (max(len(bins), 1) * p.sheet_length * p.sheet_width)
    return Nesting(len(bins), placements, util, unplaced)


def write_nesting_dxf(design: Design, nesting: Nesting, out_dir: Path) -> list[Path]:
    p = design.params
    paths = []
    for si in range(nesting.sheets):
        doc = _new_doc()
        msp = doc.modelspace()
        msp.add_lwpolyline([(0, 0), (p.sheet_length, 0), (p.sheet_length, p.sheet_width), (0, p.sheet_width)],
                           close=True, dxfattribs={"layer": "SHEET_NOCUT"})
        for pl in nesting.placements:
            if pl.sheet == si:
                draw_part(msp, pl.part, pl)
        _note(doc, design, f"Nesting sheet {si + 1}/{nesting.sheets} | {p.sheet_length:g} x {p.sheet_width:g} x "
                           f"{p.thickness:g} mm {p.material}")
        path = out_dir / f"nesting_sheet_{si + 1:02d}.dxf"
        doc.saveas(path)
        paths.append(path)
    return paths


def export_cnc(design: Design, out_dir) -> tuple[list[Path], Nesting]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for part in design.flats:
        safe = part.name.lower().replace(" ", "_").replace("(", "").replace(")", "")
        path = out / f"{part.code}_{safe}.dxf"
        write_part_dxf(part, path, design)
        paths.append(path)
    nesting = nest(design)
    paths += write_nesting_dxf(design, nesting, out)
    return paths, nesting
