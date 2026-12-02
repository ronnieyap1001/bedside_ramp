"""CNC cut files (DXF, 1:1 mm) and stock-panel nesting.

Layer convention (also written into each file's properties):
    CUT_OUTSIDE              through cut, cutter outside the line (part profile)
    CUT_INSIDE               through cut, cutter inside the line (cabinet openings)
    POCKET_<d>MM             pocket d mm deep from the face shown (housings, grooves, recesses)
    POCKET_BACK_<d>MM        pocket d mm deep from the other face (flip the part)
    DRILL_<d>MM              drill through, diameter d
    DRILL_<d>MM_<k>DEEP      blind hole, diameter d, k mm deep from the face shown
    BEVEL_NOCUT              where a saw bevel meets the face shown (secondary saw operation)
    GRAIN_NOCUT              grain direction arrow (solid wood: keep it along the part length)
    LABEL_NOCUT              part number, for reference / light engrave only
    SHEET_NOCUT              stock panel outline (nesting files only)
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import ezdxf
from shapely.geometry import Point, Polygon
from shapely.ops import polylabel, unary_union

from .geom2d import Pt, bulge_points
from .geometry import Design, FlatPart

LAYERS = {
    "CUT_OUTSIDE": 1,
    "CUT_INSIDE": 5,
    "BEVEL_NOCUT": 30,
    "GRAIN_NOCUT": 8,
    "LABEL_NOCUT": 8,
    "SHEET_NOCUT": 9,
}
LAYER_NOTE = ("CUT_OUTSIDE=profile, CUT_INSIDE=opening, POCKET_xMM=pocket x mm deep from the face shown, "
              "POCKET_BACK_xMM=from the other face, DRILL_dMM=through hole, DRILL_dMM_kDEEP=blind hole, "
              "BEVEL_NOCUT=saw bevel line, GRAIN_NOCUT=grain direction, *_NOCUT=reference only")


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


def pocket_layer(depth: float, face: str) -> str:
    return f"POCKET_{'BACK_' if face == 'back' else ''}{depth:g}MM"


def drill_layer(dia: float, depth: float | None, face: str = "top") -> str:
    if depth is None:
        return f"DRILL_{dia:g}MM"
    return f"DRILL_{'BACK_' if face == 'back' else ''}{dia:g}MM_{depth:g}DEEP"


# --- placement transforms ---------------------------------------------------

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
    if pl.rotated:  # 90° CCW, shifted back into the positive quadrant
        x, y = h - y, x
    return x + pl.x, y + pl.y


def label_spot(part: FlatPart) -> tuple[float, float, float]:
    """Most open point of solid material (polylabel) and a text height that fits there."""
    poly = Polygon(bulge_points(part.outline, 8)).buffer(0)
    holes = [Polygon(bulge_points(c, 8)) for c in part.cutouts]
    holes += [Polygon(bulge_points(pk.loop, 8)) for pk in part.pockets if pk.face == "top"]
    holes += [Point(h.x, h.y).buffer(h.dia / 2) for h in part.holes]
    if holes:
        poly = poly.difference(unary_union(holes).buffer(2.0))
    if poly.geom_type != "Polygon":
        geoms = [g for g in getattr(poly, "geoms", []) if g.geom_type == "Polygon"]
        poly = max(geoms, key=lambda g: g.area) if geoms else Polygon(bulge_points(part.outline, 8))
    pt = polylabel(poly, tolerance=1.0)
    dist = poly.boundary.distance(pt)
    n = max(len(part.code), 2)
    size = max(3.0, min(25.0, dist * 0.9, 2 * dist / (0.75 * n)))
    return pt.x, pt.y, size


def draw_part(msp, part: FlatPart, pl: Placement | None = None, label: bool = True, grain: bool = True) -> None:
    doc = msp.doc
    _, h = part.size
    rot = 90 if (pl and pl.rotated) else 0

    def tf(p):
        return _tf(p, pl, h)

    def poly(loop, layer):
        msp.add_lwpolyline([(*tf(q), q[2]) for q in loop], format="xyb", close=True, dxfattribs={"layer": layer})

    poly(part.outline, "CUT_OUTSIDE")
    for c in part.cutouts:
        poly(c, "CUT_INSIDE")
    for pk in part.pockets:
        poly(pk.loop, _ensure_layer(doc, pocket_layer(pk.depth, pk.face), 3 if pk.face == "top" else 4))
    for hl in part.holes:
        lay = _ensure_layer(doc, drill_layer(hl.dia, hl.depth, hl.face), 6)
        msp.add_circle(tf((hl.x, hl.y)), hl.dia / 2, dxfattribs={"layer": lay})
    for a, b in part.bevels:
        msp.add_line(tf(a), tf(b), dxfattribs={"layer": "BEVEL_NOCUT"})
    if label or grain:
        cx, cy, size = label_spot(part)
        if label:
            txt = part.code if pl is None or part.qty == 1 else f"{part.code}#{pl.index + 1}"
            t = msp.add_text(txt, height=size, dxfattribs={"layer": "LABEL_NOCUT", "rotation": rot})
            t.set_placement(tf((cx, cy + size * 0.35)), align=ezdxf.enums.TextEntityAlignment.MIDDLE_CENTER)
        if grain and part.grain == "x":
            w, _ = part.size
            ln = min(0.35 * w, 120.0, 2.0 * size)   # size <= 0.9 x clearance, so the arrow stays in the clear area
            y = cy - size * 0.55
            a, b = (cx - ln / 2, y), (cx + ln / 2, y)
            msp.add_line(tf(a), tf(b), dxfattribs={"layer": "GRAIN_NOCUT"})
            for tip, sgn in ((a, 1), (b, -1)):
                for dy in (2.5, -2.5):
                    msp.add_line(tf(tip), tf((tip[0] + sgn * 6.0, tip[1] + dy)), dxfattribs={"layer": "GRAIN_NOCUT"})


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
    cv.append("Layers", LAYER_NOTE[:250])


# --- nesting (MaxRects, best short side fit) ----------------------------------

@dataclass
class _Rect:
    x: float
    y: float
    w: float
    h: float


class _MaxRects:
    def __init__(self, w: float, h: float, allow_rotate: bool = True):
        self.w, self.h = w, h
        self.allow_rotate = allow_rotate
        self.free = [_Rect(0, 0, w, h)]

    def insert(self, w: float, h: float) -> tuple[float, float, bool] | None:
        best = None
        options = ((w, h, False), (h, w, True)) if self.allow_rotate else ((w, h, False),)
        for fr in self.free:
            for rw, rh, rot in options:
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
    utilisation: float      # 0..1 of stock area used by parts
    unplaced: list[str]
    thickness: list[float] = field(default_factory=list)   # board thickness of each stock panel

    def by_thickness(self) -> dict[float, int]:
        out: dict[float, int] = {}
        for t in self.thickness:
            out[t] = out.get(t, 0) + 1
        return dict(sorted(out.items(), reverse=True))

    def describe(self) -> str:
        return " + ".join(f"{n} × {t:g} mm" for t, n in self.by_thickness().items())


def nest(design: Design) -> Nesting:
    """Bounding-box nesting, one set of stock panels per board thickness.
    With keep_grain, parts keep their grain (x) along the stock length."""
    p = design.params
    g, m = p.part_gap, p.sheet_margin
    W = p.sheet_length - 2 * m + g
    H = p.sheet_width - 2 * m + g
    items = []
    for part in design.flats:
        for i in range(part.qty):
            w, h = part.size
            items.append((part, i, w, h))
    items.sort(key=lambda it: (-it[0].thickness, -(it[2] * it[3]), -it[2]))

    bins: list[_MaxRects] = []
    bin_t: list[float] = []
    placements: list[Placement] = []
    unplaced: list[str] = []
    for part, i, w, h in items:
        placed = False
        for si, b in enumerate(bins):
            if bin_t[si] != part.thickness:
                continue
            r = b.insert(w + g, h + g)
            if r:
                placements.append(Placement(part, i, si, r[0] + m, r[1] + m, r[2]))
                placed = True
                break
        if not placed:
            b = _MaxRects(W, H, allow_rotate=not p.keep_grain)
            r = b.insert(w + g, h + g)
            if r is None:
                unplaced.append(part.code)
                continue
            bins.append(b)
            bin_t.append(part.thickness)
            placements.append(Placement(part, i, len(bins) - 1, r[0] + m, r[1] + m, r[2]))
    used = sum(pl.part.area_m2 for pl in placements) * 1e6
    util = used / (max(len(bins), 1) * p.sheet_length * p.sheet_width)
    return Nesting(len(bins), placements, util, unplaced, bin_t)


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
        _note(doc, design, f"Nesting {si + 1}/{nesting.sheets} | stock {p.sheet_length:g} x {p.sheet_width:g} x "
                           f"{nesting.thickness[si]:g} mm {p.species} | grain along the stock length")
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
