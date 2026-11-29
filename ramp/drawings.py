"""2D mechanical drawings (A3, third-angle projection) as DXF and PDF.

Sheets are drawn in paper millimetres; geometry is scaled by the sheet scale and
dimensions use DIMLFAC so they read true size.

Sheet 1  Assembly: front / top / right views with hidden lines + dimensions + parts list
Sheet 2  Isometric + exploded isometric with item balloons + assembly notes
Sheet 3+ One detail sheet per CNC part (+ hole table)
Last     Nesting layout(s)
"""
from __future__ import annotations

import datetime as _dt
import math
from pathlib import Path

import ezdxf
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from build123d import Compound, Location, Vector  # noqa: E402
from ezdxf.addons.drawing import Frontend, RenderContext  # noqa: E402
from ezdxf.addons.drawing.config import (BackgroundPolicy, ColorPolicy, Configuration,  # noqa: E402
                                         LinePolicy)
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend  # noqa: E402
from ezdxf.enums import TextEntityAlignment  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

from .bom import Bom  # noqa: E402
from .cnc import Nesting, draw_part  # noqa: E402
from .geometry import Design, FlatPart, bbox, bulge_points  # noqa: E402
from .model3d import Part3D  # noqa: E402

A3 = (420.0, 297.0)
FRAME = 10.0
SCALES = [1, 2, 5, 10, 20, 25, 50]  # ISO 5455 preferred

LAYERS = {
    "FRAME": (7, 50), "VISIBLE": (7, 50), "HIDDEN": (8, 18), "DIM": (7, 18), "TEXT": (7, 25),
    "TABLE": (7, 25), "CENTER": (8, 13), "CUT_OUTSIDE": (7, 50), "CUT_INSIDE": (7, 50),
    "LABEL_NOCUT": (8, 13), "SHEET_NOCUT": (8, 25), "BALLOON": (7, 25),
}


# ----------------------------------------------------------------------------
# Sheet helper
# ----------------------------------------------------------------------------

class Sheet:
    def __init__(self, title: str, design: Design, scale_den: float | None = 1):
        self.doc = ezdxf.new("R2010", setup=True)
        self.doc.units = ezdxf.units.MM
        self.msp = self.doc.modelspace()
        self.title = title
        self.design = design
        self.scale_den = scale_den
        for name, (color, lw) in LAYERS.items():
            lay = self.doc.layers.add(name, color=color)
            lay.dxf.lineweight = lw
        self.doc.layers.get("HIDDEN").dxf.linetype = "DASHED"
        self.doc.layers.get("CENTER").dxf.linetype = "CENTER"
        self.doc.header["$LTSCALE"] = 0.25
        self.doc.header["$PSLTSCALE"] = 0
        ds = self.doc.dimstyles.get("EZDXF")
        ds.dxf.dimtxt = 2.5
        ds.dxf.dimasz = 2.2
        ds.dxf.dimexe = 1.5
        ds.dxf.dimexo = 1.0
        ds.dxf.dimgap = 0.8
        ds.dxf.dimdec = 0
        ds.dxf.dimadec = 1
        ds.dxf.dimtad = 1
        ds.dxf.dimlfac = scale_den or 1

    # primitives ---------------------------------------------------------
    def line(self, a, b, layer="VISIBLE"):
        self.msp.add_line(a, b, dxfattribs={"layer": layer})

    def poly(self, pts, layer="VISIBLE", close=False):
        self.msp.add_lwpolyline(pts, close=close, dxfattribs={"layer": layer})

    def text(self, s, at, h=2.5, align=TextEntityAlignment.LEFT, layer="TEXT", rot=0.0):
        t = self.msp.add_text(str(s), height=h, dxfattribs={"layer": layer, "rotation": rot})
        t.set_placement(at, align=align)
        return t

    def hdim(self, p1, p2, y, override=None, dimlfac=None):
        """Horizontal dimension between p1 and p2 with dimension line at y (paper)."""
        ov = {"dimlfac": dimlfac or self.scale_den or 1}
        dim = self.msp.add_linear_dim(base=(p1[0], y), p1=p1, p2=p2, angle=0, dimstyle="EZDXF",
                                      override=ov, text=override or "<>", dxfattribs={"layer": "DIM"})
        dim.render()

    def vdim(self, p1, p2, x, override=None, dimlfac=None):
        ov = {"dimlfac": dimlfac or self.scale_den or 1}
        dim = self.msp.add_linear_dim(base=(x, p1[1]), p1=p1, p2=p2, angle=90, dimstyle="EZDXF",
                                      override=ov, text=override or "<>", dxfattribs={"layer": "DIM"})
        dim.render()

    def adim(self, p1, p2, dist, dimlfac=None):
        ov = {"dimlfac": dimlfac or self.scale_den or 1}
        dim = self.msp.add_aligned_dim(p1=p1, p2=p2, distance=dist, dimstyle="EZDXF", override=ov,
                                       dxfattribs={"layer": "DIM"})
        dim.render()

    def angdim(self, base, center, p1, p2):
        dim = self.msp.add_angular_dim_3p(base=base, center=center, p1=p1, p2=p2, dimstyle="EZDXF",
                                          dxfattribs={"layer": "DIM"})
        dim.render()

    def table(self, x, y_top, cols: list[tuple[str, float]], rows: list[list], row_h=5.0, h=2.2):
        """Simple grid table; returns bottom y."""
        width = sum(w for _, w in cols)
        y = y_top
        allrows = [[c for c, _ in cols]] + rows
        for ri, r in enumerate(allrows):
            self.line((x, y), (x + width, y), "TABLE")
            cx = x
            for (_, w), val in zip(cols, r):
                self.text(val, (cx + 1.2, y - row_h + 1.4), h=h, layer="TABLE")
                cx += w
            y -= row_h
        self.line((x, y), (x + width, y), "TABLE")
        cx = x
        for _, w in cols:
            self.line((cx, y_top), (cx, y), "TABLE")
            cx += w
        self.line((cx, y_top), (cx, y), "TABLE")
        return y

    # frame & title block -------------------------------------------------
    def frame(self, sheet_no: int, sheet_count: int, scale_text: str, extra: str = ""):
        W, H = A3
        p = self.design.params
        self.poly([(FRAME, FRAME), (W - FRAME, FRAME), (W - FRAME, H - FRAME), (FRAME, H - FRAME)], "FRAME", True)
        x0, y0, x1 = W - FRAME - 170, FRAME, W - FRAME
        rows = [y0, y0 + 8, y0 + 16, y0 + 24, y0 + 36]
        self.poly([(x0, y0), (x1, y0), (x1, rows[-1]), (x0, rows[-1])], "FRAME", True)
        for r in rows[1:-1]:
            self.line((x0, r), (x1, r), "FRAME")
        for cx in (x0 + 60, x0 + 115):
            self.line((cx, y0), (cx, rows[3]), "FRAME")
        cells = [
            (rows[0], [("SHEET", f"{sheet_no} / {sheet_count}"), ("REV", p.revision), ("DATE", _dt.date.today().isoformat())]),
            (rows[1], [("SCALE", scale_text), ("UNITS", "mm"), ("PROJECTION", "Third angle")]),
            (rows[2], [("MATERIAL", f"{p.thickness:g} mm {p.material}"[:26]), ("CONFIG", p.config_id()), ("DRAWN", p.drawn_by or "-")]),
        ]
        for ry, items in cells:
            for (label, val), cx in zip(items, (x0, x0 + 60, x0 + 115)):
                self.text(label, (cx + 1.5, ry + 5.6), h=1.6)
                self.text(val, (cx + 1.5, ry + 1.6), h=2.6)
        self.text(p.project_name.upper(), (x0 + 2, rows[3] + 6.5), h=4.2)
        self.text(self.title + (f" — {extra}" if extra else ""), (x0 + 2, rows[3] + 1.8), h=2.8)


# ----------------------------------------------------------------------------
# Projection helpers
# ----------------------------------------------------------------------------

def _edge_pts(edge, chord=1.0) -> list[tuple[float, float]]:
    try:
        ln = edge.length
    except Exception:  # pragma: no cover
        ln = 1
    if edge.geom_type.name == "LINE":
        a, b = edge.position_at(0), edge.position_at(1)
        return [(a.X, a.Y), (b.X, b.Y)]
    n = max(6, min(120, int(ln / chord)))
    return [(v.X, v.Y) for v in (edge.position_at(i / n) for i in range(n + 1))]


def project(shape, view_dir, up=(0, 0, 1)):
    """Orthographic hidden-line projection. view_dir points from camera to model."""
    vd = np.asarray(view_dir, float)
    cam = tuple(-vd / np.linalg.norm(vd) * 100000)
    vis, hid = shape.project_to_viewport(cam, viewport_up=up, look_at=(0, 0, 0))
    return [_edge_pts(e) for e in vis], [_edge_pts(e) for e in hid]


def view_basis(view_dir, up=(0, 0, 1)):
    d = np.asarray(view_dir, float)
    d /= np.linalg.norm(d)
    right = np.cross(d, np.asarray(up, float))
    right /= np.linalg.norm(right)
    return right, np.cross(right, d)


def _pl_bbox(pls):
    pts = [p for pl in pls for p in pl]
    return bbox(pts)


def _place(sheet: Sheet, pls, s, dx, dy, layer):
    for pl in pls:
        sheet.poly([(dx + s * x, dy + s * y) for x, y in pl], layer)


def _scale_text(den: float) -> str:
    return "1:1" if den == 1 else f"1:{den:g}"


def _pick_scale(fit_w, fit_h, need_w, need_h) -> float:
    for den in SCALES:
        if need_w / den <= fit_w and need_h / den <= fit_h:
            return den
    return SCALES[-1]


# ----------------------------------------------------------------------------
# Sheets
# ----------------------------------------------------------------------------

def assembly_sheet(design: Design, comp: Compound, n: int, total: int) -> Sheet:
    p, d = design.params, design.derived
    L, W, H = p.length, p.width, p.height
    Hm = H + p.side_lip + p.carpet_thickness + p.cleat_height + 5
    den = _pick_scale(355, 165, L + W, Hm + W)
    s = 1 / den
    sh = Sheet("General arrangement", design, den)

    ox, oy = 24.0, 76.0                 # front view origin (x=0, z=0)
    top_oy = oy + Hm * s + 24           # top view origin (y=0)
    rx = ox + L * s + 26                # right view origin (y=0)

    vis, hid = project(comp, (0, 1, 0))           # front: looking +Y, u = X, v = Z
    _place(sh, hid, s, ox, oy, "HIDDEN")
    _place(sh, vis, s, ox, oy, "VISIBLE")
    vis, hid = project(comp, (0, 0, -1), up=(0, 1, 0))   # top: u = X, v = Y
    _place(sh, hid, s, ox, top_oy, "HIDDEN")
    _place(sh, vis, s, ox, top_oy, "VISIBLE")
    vis, hid = project(comp, (-1, 0, 0))          # right (bed end): u = Y, v = Z
    _place(sh, hid, s, rx, oy, "HIDDEN")
    _place(sh, vis, s, rx, oy, "VISIBLE")

    F = lambda x, z: (ox + x * s, oy + z * s)  # noqa: E731
    sh.text("FRONT VIEW (SIDE ELEVATION)", (ox, oy - 22), h=2.8)
    sh.text("TOP VIEW", (ox, top_oy + W * s + 4), h=2.8)
    sh.text("RIGHT VIEW (BED END)", (rx, oy - 22), h=2.8)

    # front view dimensions
    sh.hdim(F(0, 0), F(L, 0), oy - 12)
    sh.vdim(F(L, 0), F(L, H), ox + L * s + 9)
    run = d.run
    sh.hdim(F(run, H), F(L, H), oy + (H + p.side_lip) * s + 10)
    lo, hi = d.deck_low_s, d.deck_high_s
    cA, sA = math.cos(d.angle_rad), math.sin(d.angle_rad)
    t_lo = (lo * cA - d.tip_offset, lo * sA)
    t_hi = (hi * cA - d.tip_offset, hi * sA)
    sh.adim(F(*t_lo), F(*t_hi), 10)
    cx = -d.tip_offset
    r = L * 0.2
    sh.angdim(base=F(cx + r * 0.95 * math.cos(d.angle_rad / 2), r * 0.95 * math.sin(d.angle_rad / 2)),
              center=F(cx, 0), p1=F(cx + r, 0), p2=F(cx + r * cA, r * sA))

    # top + right view dimensions
    sh.vdim((ox + L * s, top_oy), (ox + L * s, top_oy + W * s), ox + L * s + 9)
    sh.hdim((rx, oy), (rx + W * s, oy), oy - 12)

    # notes
    notes = [
        f"Slope {d.angle_deg:.1f}°  ·  walkway clear width {d.inner_width:g}  ·  finished height incl. carpet {d.finished_height:g}",
        f"Panels {p.thickness:g} mm {p.material}; dados {p.dado_depth:g} deep, {p.thickness + p.dado_clearance:g} wide; "
        f"cleats {design.cleat_count} × {p.cleat_width:g}×{p.cleat_height:g} @ {p.cleat_spacing:g} c/c",
        "Hidden lines dashed. All dimensions in mm. Do not scale; cut from DXF files.",
    ]
    for i, nt in enumerate(notes):
        sh.text(nt, (FRAME + 4, 36 - i * 4.4), h=2.3)

    sh.frame(n, total, _scale_text(den))
    return sh


def iso_sheet(design: Design, parts: list[Part3D], comp: Compound, bom: Bom, n: int, total: int) -> Sheet:
    sh = Sheet("Isometric & exploded view", design, None)
    vd = (1.0, 1.25, -0.85)          # camera at front-left-above (floor end, right side)
    right, upv = view_basis(vd)

    # assembled iso (left)
    vis, _ = project(comp, vd)
    x0, y0, x1, y1 = _pl_bbox(vis)
    s = min(185 / (x1 - x0), 150 / (y1 - y0))
    dx, dy = 20 - x0 * s, 128 - y0 * s
    _place(sh, vis, s, dx, dy, "VISIBLE")
    sh.text("ISOMETRIC (NTS)", (20, 120), h=2.8)

    # exploded iso (right) with balloons
    exploded = []
    for pt in parts:
        ex = pt.explode
        exploded.append(pt.solid.moved(Location(ex)))
    ecomp = Compound(exploded)
    vis, _ = project(ecomp, vd)
    x0, y0, x1, y1 = _pl_bbox(vis)
    s2 = min(180 / (x1 - x0), 150 / (y1 - y0))
    dx2, dy2 = 222 - x0 * s2, 130 - y0 * s2
    _place(sh, vis, s2, dx2, dy2, "VISIBLE")
    sh.text("EXPLODED VIEW (NTS)", (222, 124), h=2.8)

    item_of = {}
    for i, f in enumerate(design.flats, 1):
        item_of[f.code] = i
    item_of["C1"] = len(design.flats) + 1
    item_of["CP"] = len(design.flats) + 2
    seen = set()
    for pt, so in zip(parts, exploded):
        key = pt.code.split("-")[0] if pt.code.startswith(("C1",)) else pt.code
        if key in seen:
            continue
        seen.add(key)
        c = _anchor(pt, so, design)
        u = np.dot([c.X, c.Y, c.Z], right) * s2 + dx2
        v = np.dot([c.X, c.Y, c.Z], upv) * s2 + dy2
        bx, by = u + 14, v + 12
        sh.line((u, v), (bx - 3.2 * 0.7, by - 3.2 * 0.7), "BALLOON")
        sh.msp.add_circle((bx, by), 3.2, dxfattribs={"layer": "BALLOON"})
        sh.text(str(item_of.get(key, "?")), (bx, by), h=2.6, align=TextEntityAlignment.MIDDLE_CENTER, layer="BALLOON")

    p = design.params
    steps = [
        "ASSEMBLY SEQUENCE",
        "1. Dry-fit all panels into the dados of one side panel (pocket face up).",
        "2. Glue dados; fit cubby floor, back panel, landing and deck.",
        "3. Glue and fit the second side panel; clamp square.",
        f"4. Drive {design.screw_count} × 4×40 countersunk screws through the pilot holes.",
        "5. Glue carpet to deck + landing in one piece; wrap the floor nose.",
        f"6. Fix {design.cleat_count} cleats over the carpet, 2 screws each (3.5×25).",
        "7. Fit 4 felt / anti-slip pads under the side panels.",
        f"Finished height incl. carpet {design.derived.finished_height:g} mm. Slope {design.derived.angle_deg:.1f}°.",
    ]
    for i, s_ in enumerate(steps):
        sh.text(s_, (FRAME + 6, 104 - i * 4.8), h=2.8 if i == 0 else 2.3)
    rows = []
    for ln in bom.lines:
        size = ""
        if ln.length:
            size = f"{ln.length:g}" + (f" × {ln.width:g}" if ln.width else "")
        rows.append([str(ln.item), ln.part_no, ln.description[:28], f"{ln.qty:g}", size, ln.spec])
    cols = [("ITEM", 10), ("PART", 13), ("DESCRIPTION", 58), ("QTY", 9), ("SIZE (mm)", 42), ("SPEC", 38)]
    sh.table(A3[0] - FRAME - 170, FRAME + 40 + 4.6 * (len(rows) + 1), cols, rows, row_h=4.6, h=2.0)
    sh.frame(n, total, "NTS", p.window != "none" and f"window: {p.window}" or "")
    return sh


def _anchor(pt: Part3D, solid, design: Design):
    """A point on solid material for balloon leaders (side panels' centre is in the window)."""
    c = solid.center()
    if pt.code.startswith("P1"):
        p = design.params
        ex, _, ez = pt.explode
        return Vector(p.length - 25 + ex, c.Y, p.height * 0.55 + ez)
    return c


def part_sheet(design: Design, part: FlatPart, item: int, n: int, total: int) -> Sheet:
    w, h = part.size
    holes_cols = 3
    rows_per_col = math.ceil(len(part.holes) / holes_cols) if part.holes else 0
    table_h = (rows_per_col + 1) * 4.0 if part.holes else 0
    top_limit = A3[1] - FRAME - (table_h + 14 if part.holes else 14)
    ox, oy = 40.0, 88.0
    den = _pick_scale(330, top_limit - oy, w, h)
    s = 1 / den
    sh = Sheet(f"Part {part.code} — {part.name}", design, den)
    # draw the CNC geometry scaled into the sheet
    tmp = ezdxf.new()
    draw_part(tmp.modelspace(), part, label=False)
    for e in tmp.modelspace():
        layer = e.dxf.layer
        if e.dxftype() == "LWPOLYLINE":
            pts = e.get_points("xyb")
            pocket = layer.startswith("POCKET")
            pts2 = [(ox + x * s, oy + y * s, b) for x, y, b in pts]
            sh.msp.add_lwpolyline(pts2, format="xyb", close=e.closed,
                                  dxfattribs={"layer": "HIDDEN" if pocket else "VISIBLE"})
            if pocket:
                hatch = sh.msp.add_hatch(color=8, dxfattribs={"layer": "DIM"})
                hatch.set_pattern_fill("ANSI31", scale=0.4)
                hatch.paths.add_polyline_path([(x, y) for x, y, _ in pts2], is_closed=True)
        elif e.dxftype() == "CIRCLE":
            c = e.dxf.center
            sh.msp.add_circle((ox + c.x * s, oy + c.y * s), max(e.dxf.radius * s, 0.35), dxfattribs={"layer": "VISIBLE"})

    P = lambda x, y: (ox + x * s, oy + y * s)  # noqa: E731
    # overall dimensions
    sh.hdim(P(0, 0), P(w, 0), oy - 12)
    sh.vdim(P(w, 0), P(w, h), ox + w * s + 10)
    # window: chain dimensions inside the opening and on the left
    if part.cutouts:
        cx0, cy0, cx1, cy1 = bbox(bulge_points(part.cutouts[0]))
        yb = oy + cy0 * s + 6
        sh.hdim(P(0, cy0), P(cx0, cy0), yb)
        sh.hdim(P(cx0, cy0), P(cx1, cy0), yb)
        sh.vdim(P(0, 0), P(0, cy0), ox - 10)
        sh.vdim(P(0, cy0), P(0, cy1), ox - 10)
    # flat top (landing) of side panels
    top = sorted(q for q in part.outline if abs(q[1] - h) < 1e-3)
    if part.pockets and len(top) == 2:
        sh.hdim(P(top[0][0], h), P(top[1][0], h), oy + h * s + 9)

    # info block
    p = design.params
    info = [
        f"ITEM {item}   PART {part.code}   QTY {part.qty}",
        f"Material: {part.thickness:g} mm {part.material}",
        f"Cut size (bounding box): {w:.1f} × {h:.1f} mm   Area {part.area_m2:.3f} m²",
    ]
    if part.pockets:
        info.append(f"Hatched = pocket {part.pocket_depth:g} mm deep on inner face (width {p.thickness + p.dado_clearance:g})")
    if part.cutouts:
        info.append(f"Window: through cut, corner radius R{p.window_radius:g}")
    if part.holes:
        info.append(f"{len(part.holes)} × Ø{part.holes[0][2]:g} through, countersink on OUTER face")
    info.append(part.notes)
    info.append("Origin = lower-left of part, viewed from the pocket (top) face. Cut from DXF.")
    for i, s_ in enumerate(info):
        sh.text(s_, (FRAME + 6, 60 - i * 4.4), h=2.4)

    if part.holes:
        rows = [[f"H{i + 1}", f"{x:.1f}", f"{y:.1f}"] for i, (x, y, _) in enumerate(part.holes)]
        cols = [("HOLE", 12), ("X", 18), ("Y", 18)]
        ytop = A3[1] - FRAME - 6
        for ci in range(holes_cols):
            chunk = rows[ci * rows_per_col:(ci + 1) * rows_per_col]
            if chunk:
                sh.table(A3[0] - FRAME - 6 - (holes_cols - ci) * 52, ytop, cols, chunk, row_h=4.0, h=1.8)
        sh.text("HOLE TABLE (from part origin)", (A3[0] - FRAME - 6 - holes_cols * 52, ytop + 1.5), h=2.2)
    sh.frame(n, total, _scale_text(den))
    return sh


def nesting_sheet(design: Design, nesting: Nesting, si: int, n: int, total: int) -> Sheet:
    p = design.params
    den = _pick_scale(390, 200, p.sheet_length, p.sheet_width)
    s = 1 / den
    sh = Sheet(f"Nesting sheet {si + 1} of {nesting.sheets}", design, den)
    ox, oy = 18.0, 62.0
    tmp = ezdxf.new()
    m = tmp.modelspace()
    m.add_lwpolyline([(0, 0), (p.sheet_length, 0), (p.sheet_length, p.sheet_width), (0, p.sheet_width)],
                     close=True, dxfattribs={"layer": "SHEET_NOCUT"})
    for pl in nesting.placements:
        if pl.sheet == si:
            draw_part(m, pl.part, pl)
    for e in m:
        if e.dxftype() == "LWPOLYLINE":
            pts = [(ox + x * s, oy + y * s, b) for x, y, b in e.get_points("xyb")]
            lay = e.dxf.layer
            target = "HIDDEN" if lay.startswith("POCKET") else ("SHEET_NOCUT" if lay == "SHEET_NOCUT" else "VISIBLE")
            sh.msp.add_lwpolyline(pts, format="xyb", close=e.closed, dxfattribs={"layer": target})
        elif e.dxftype() == "CIRCLE":
            c = e.dxf.center
            sh.msp.add_circle((ox + c.x * s, oy + c.y * s), max(e.dxf.radius * s, 0.3), dxfattribs={"layer": "VISIBLE"})
        elif e.dxftype() == "TEXT":
            ins = e.dxf.align_point if e.dxf.hasattr("align_point") else e.dxf.insert
            sh.text(e.dxf.text, (ox + ins.x * s, oy + ins.y * s), h=max(1.6, e.dxf.height * s),
                    align=TextEntityAlignment.MIDDLE_CENTER, rot=e.dxf.rotation)
    sh.hdim((ox, oy), (ox + p.sheet_length * s, oy), oy - 10)
    sh.vdim((ox + p.sheet_length * s, oy), (ox + p.sheet_length * s, oy + p.sheet_width * s), ox + p.sheet_length * s + 8)
    on = [pl for pl in nesting.placements if pl.sheet == si]
    used = sum(pl.part.area_m2 for pl in on) * 1e6 / (p.sheet_length * p.sheet_width)
    sh.text(f"Stock {p.sheet_length:g} × {p.sheet_width:g} × {p.thickness:g} mm {p.material}  ·  "
            f"{len(on)} parts  ·  utilisation {used * 100:.0f}%  ·  gap {p.part_gap:g}, margin {p.sheet_margin:g}",
            (FRAME + 6, 40), h=2.6)
    sh.text("Bounding-box nesting for quoting. Your CNC shop may re-nest with their own CAM.", (FRAME + 6, 35), h=2.3)
    sh.frame(n, total, _scale_text(den))
    return sh


# ----------------------------------------------------------------------------
# Rendering
# ----------------------------------------------------------------------------

def render_pdf(sheets: list[Sheet], path: Path) -> None:
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.BLACK,
                        line_policy=LinePolicy.ACCURATE, lineweight_scaling=1.0, min_lineweight=0.12)
    with PdfPages(path) as pdf:
        for sh in sheets:
            fig = plt.figure(figsize=(A3[0] / 25.4, A3[1] / 25.4))
            ax = fig.add_axes((0, 0, 1, 1))
            Frontend(RenderContext(sh.doc), MatplotlibBackend(ax), config=cfg).draw_layout(sh.msp, finalize=False)
            ax.set_xlim(0, A3[0])
            ax.set_ylim(0, A3[1])
            ax.set_aspect("equal")
            ax.axis("off")
            pdf.savefig(fig)
            plt.close(fig)


def export_drawings(design: Design, parts: list[Part3D], bom: Bom, nesting: Nesting, out_dir) -> list[Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    comp = Compound([pt.solid for pt in parts])
    total = 2 + len(design.flats) + nesting.sheets
    asm = [assembly_sheet(design, comp, 1, total), iso_sheet(design, parts, comp, bom, 2, total)]
    detail = [part_sheet(design, f, i, 3 + i - 1, total) for i, f in enumerate(design.flats, 1)]
    nest = [nesting_sheet(design, nesting, si, 3 + len(design.flats) + si, total) for si in range(nesting.sheets)]

    files = []
    asm[0].doc.saveas(out / "assembly_A3.dxf")
    files.append(out / "assembly_A3.dxf")
    render_pdf(asm, out / "assembly_A3.pdf")
    files.append(out / "assembly_A3.pdf")
    render_pdf(detail, out / "parts_A3.pdf")
    files.append(out / "parts_A3.pdf")
    render_pdf(nest, out / "nesting_A3.pdf")
    files.append(out / "nesting_A3.pdf")
    render_pdf(asm + detail + nest, out / "drawing_set_A3.pdf")
    files.append(out / "drawing_set_A3.pdf")
    return files
