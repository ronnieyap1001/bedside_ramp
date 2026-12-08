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
import os
import tempfile
from pathlib import Path

import ezdxf

# matplotlib needs a writable config/cache folder; on Vercel only /tmp is writable
os.environ.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(), "matplotlib"))
import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from ezdxf.addons.drawing import Frontend, RenderContext  # noqa: E402
from ezdxf.addons.drawing.config import (BackgroundPolicy, ColorPolicy, Configuration,  # noqa: E402
                                         LinePolicy)
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend  # noqa: E402
from ezdxf.enums import TextEntityAlignment  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

from .bom import Bom  # noqa: E402
from .cnc import Nesting, draw_part  # noqa: E402
from .geom2d import bbox, bulge_points  # noqa: E402
from .geometry import Design, FlatPart  # noqa: E402
from .params import NOSE, PLATE, material_name  # noqa: E402
from .hlr import project, view_basis  # noqa: E402
from .layout import HEADBOARD, arranged, arrangement_text, bed_parts, block_transforms, footprint  # noqa: E402
from .solids import SolidPart as Part3D  # noqa: E402

A3 = (420.0, 297.0)
FRAME = 10.0
SCALES = [1, 2, 5, 10, 20, 25, 50]  # ISO 5455 preferred

LAYERS = {
    "FRAME": (7, 50), "VISIBLE": (7, 50), "HIDDEN": (8, 18), "DIM": (7, 18), "TEXT": (7, 25),
    "TABLE": (7, 25), "CENTER": (8, 13), "CUT_OUTSIDE": (7, 50), "CUT_INSIDE": (7, 50),
    "LABEL_NOCUT": (8, 13), "SHEET_NOCUT": (8, 25), "BALLOON": (7, 25), "POCKET": (8, 13),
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
        self.texts: list[tuple] = []        # (text, (x, y), height, align, rotation) for native PDF text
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
        self.texts.append((str(s), (float(at[0]), float(at[1])), h, align, rot))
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
                self.text(val, (cx + 1.2, y - row_h + max(0.4, (row_h - h) / 2)), h=h, layer="TABLE")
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
            (rows[2], [("MATERIAL", f"{p.species} {p.side_thickness:g}/{p.deck_thickness:g}/{p.panel_thickness:g}"[:26]), ("CONFIG", p.config_id()), ("DRAWN", p.drawn_by or "-")]),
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

def _fit(vis, box):
    """Scale + offset that fit polylines into box (x0, y0, x1, y1) on the sheet."""
    x0, y0, x1, y1 = _pl_bbox(vis)
    s = min((box[2] - box[0]) / max(x1 - x0, 1e-6), (box[3] - box[1]) / max(y1 - y0, 1e-6))
    dx = box[0] + ((box[2] - box[0]) - (x1 - x0) * s) / 2 - x0 * s
    dy = box[1] + ((box[3] - box[1]) - (y1 - y0) * s) / 2 - y0 * s
    return s, dx, dy


def _to_sheet(pt3, right, upv, s, dx, dy):
    return float(np.dot(pt3, right)) * s + dx, float(np.dot(pt3, upv)) * s + dy


def _balloon(sh, at, to, text, r=3.4, h=2.8):
    """Leader from `at` (on the part) to a circled label at `to`."""
    ang = math.atan2(at[1] - to[1], at[0] - to[0])
    sh.line(at, (to[0] + r * math.cos(ang), to[1] + r * math.sin(ang)), "BALLOON")
    sh.msp.add_circle(to, r, dxfattribs={"layer": "BALLOON"})
    sh.text(text, to, h=h, align=TextEntityAlignment.MIDDLE_CENTER, layer="BALLOON")


def _callout(sh, at, to, text, h=2.3):
    sh.line(at, to, "BALLOON")
    sh.msp.add_circle(at, 0.6, dxfattribs={"layer": "BALLOON"})
    left = to[0] < at[0]
    sh.text(text, (to[0] + (-1.2 if left else 1.2), to[1]), h=h,
            align=TextEntityAlignment.MIDDLE_RIGHT if left else TextEntityAlignment.MIDDLE_LEFT, layer="BALLOON")


def assembly_sheet(design: Design, parts: list[Part3D], n: int, total: int) -> Sheet:
    p, d = design.params, design.derived
    L, W, H = d.overall_length, p.width, p.height
    LA, LB, h1 = p.front_length, p.rear_length, d.h1
    lip = p.side_lip
    Hm = H + lip + 5
    den = _pick_scale(350, 160, L + W, Hm + W)
    s = 1 / den
    sh = Sheet("General arrangement", design, den)

    group_w = L * s + 36 + W * s + 24
    group_h = 30 + Hm * s + 26 + W * s + 8
    ox = max(26.0, FRAME + (A3[0] - 2 * FRAME - group_w) / 2)
    oy = max(82.0, 52 + 30 + (A3[1] - FRAME - 52 - group_h) / 2)   # front view origin (x=0, z=0)
    top_oy = oy + Hm * s + 26           # top view origin (y=0)
    rx = ox + L * s + 36                # right view origin (y=0)

    vis, hid = project(parts, (0, 1, 0))                 # front: looking +Y, u = X, v = Z
    _place(sh, hid, s, ox, oy, "HIDDEN")
    _place(sh, vis, s, ox, oy, "VISIBLE")
    # top and end views: visible edges only (their hidden lines would only clutter the view)
    vis, _ = project(parts, (0, 0, -1), up=(0, 1, 0), hidden=False)  # top: u = X, v = Y
    _place(sh, vis, s, ox, top_oy, "VISIBLE")
    vis, _ = project(parts, (-1, 0, 0), hidden=False)                # right (bed end): u = Y, v = Z
    _place(sh, vis, s, rx, oy, "VISIBLE")

    F = lambda x, z: (ox + x * s, oy + z * s)  # noqa: E731
    sh.text("FRONT VIEW (SIDE ELEVATION)", (ox, oy - 30), h=2.8)
    sh.text("TOP VIEW", (ox, top_oy + W * s + 4), h=2.8)
    sh.text("RIGHT VIEW (BED END)", (rx, oy - 30), h=2.8)

    # lengths (chain + overall) and heights
    sh.hdim(F(0, 0), F(LA, 0), oy - 10)
    sh.hdim(F(LA, 0), F(L, 0), oy - 10)
    sh.hdim(F(0, 0), F(L, 0), oy - 20)
    sh.vdim(F(L, 0), F(L, h1), ox + L * s + 9)
    sh.vdim(F(L, 0), F(L, H), ox + L * s + 18)
    if not d.front.triangle:
        sh.hdim(F(LA - p.front_flat, h1), F(LA, h1), oy + (h1 + lip) * s + 7)
    if not d.top.triangle:
        sh.hdim(F(L - p.top_flat, H), F(L, H), oy + (H + lip) * s + 7)
    for x0, z0, w in ((0.0, 0.0, d.front), (LA, h1 + d.pad, d.top)):
        A = w.angle_rad
        cx = x0 - NOSE / math.tan(A)
        r = max(60.0, min(w.x_anchor * 0.35, 260.0))
        sh.angdim(base=F(cx + r * 0.95 * math.cos(A / 2), z0 + r * 0.95 * math.sin(A / 2)), center=F(cx, z0),
                  p1=F(cx + r, z0), p2=F(cx + r * math.cos(A), z0 + r * math.sin(A)))
    for code, (bx, bz) in (("A", (LA * 0.74, h1 * 0.24)), ("B", (LA + LB * 0.5, h1 * 0.5)),
                           ("C", (LA + LB * 0.72, h1 + d.h2 * 0.3))):
        c = F(bx, bz)
        sh.msp.add_circle(c, 3.6, dxfattribs={"layer": "BALLOON"})
        sh.text(code, c, h=3.0, align=TextEntityAlignment.MIDDLE_CENTER, layer="BALLOON")

    # top + right view dimensions
    sh.vdim((ox + L * s, top_oy), (ox + L * s, top_oy + W * s), ox + L * s + 9)
    sh.hdim((rx, oy), (rx + W * s, oy), oy - 10)

    notes = [
        f"A front wedge · B rear box · C top wedge (stacks on B).  Slopes {d.front.angle_deg:.1f}° / {d.top.angle_deg:.1f}°  ·  "
        f"walkway {d.inner_width:g}",
        f"H = wood surface of the top landing; with pads and carpet {d.finished_height:g}.  "
        f"Weights A / B / C: " + " / ".join(f"{b.weight_kg:.1f}" for b in design.blocks) + " kg",
        f"{material_name(p)}: sides {d.ts:g}, walking boards {d.td:g}, other panels {d.tp:g} mm; housings {d.dado:g} deep",
        f"Surface: {'ribbed carpet ' + format(d.carpet, 'g') + ' mm' if p.tread == 'carpet' else 'bare wood'}; "
        f"openings: {p.opening_side}; hand-holds: {'yes' if p.handholds else 'no'}",
        "Hidden lines dashed. All dimensions in mm. Do not scale; cut from the DXF files.",
    ]
    for i, nt in enumerate(notes):
        sh.text(nt, (FRAME + 4, 44 - i * 4.4), h=2.2)
    sh.frame(n, total, _scale_text(den))
    return sh


def _block_anchor(design: Design, code: str) -> np.ndarray:
    """A point on the right side panel's solid border (bottom-back corner) of a block."""
    b = design.block(code)
    x0, z0 = b.origin
    return np.array([x0 + b.length - 25.0, 0.0, z0 + 25.0])


def _part_anchor(pt: Part3D) -> np.ndarray:
    v, _ = pt.mesh()
    c = (v.min(axis=0) + v.max(axis=0)) / 2
    return v[np.argmin(np.linalg.norm(v - c, axis=1))]


def iso_sheet(design: Design, parts: list[Part3D], n: int, total: int) -> Sheet:
    sh = Sheet("Isometric & exploded views", design, None)
    p, d = design.params, design.derived
    vd = (1.0, 1.25, -0.85)          # camera at front-left-above (floor end, right side)
    right, upv, _ = view_basis(vd)

    # assembled (top left)
    vis, _ = project(parts, vd, hidden=False)
    s, dx, dy = _fit(vis, (18, 160, 198, 278))
    _place(sh, vis, s, dx, dy, "VISIBLE")
    sh.text("ASSEMBLED (NTS)", (18, 152), h=2.8)

    # blocks pulled apart (top right)
    bex = {b.code: np.asarray(b.explode) for b in design.blocks}
    offs = [tuple(bex.get(pt.block, np.zeros(3))) for pt in parts]
    vis, _ = project(parts, vd, offsets=offs, hidden=False)
    s2, dx2, dy2 = _fit(vis, (214, 160, 404, 278))
    _place(sh, vis, s2, dx2, dy2, "VISIBLE")
    sh.text("BLOCKS APART (NTS)", (214, 152), h=2.8)
    for b in design.blocks:
        at = _to_sheet(_block_anchor(design, b.code) + bex[b.code], right, upv, s2, dx2, dy2)
        _balloon(sh, at, (at[0] - 10, at[1] - 9), b.code)
    stop = next((pt for pt in parts if pt.code == "B6"), None)
    if stop:
        v, _ = stop.mesh()
        tip = np.array([v[:, 0].mean(), v[:, 1].min() + 20.0, v[:, 2].max()]) + bex["B"]
        at = _to_sheet(tip, right, upv, s2, dx2, dy2)
        _callout(sh, at, (at[0] - 40, at[1] + 6), "stopper cleat")
    plates = next((pt for pt in parts if pt.code == "HP-B"), None)
    if plates:
        pr = plates.prisms[0]
        u0, v0, u1, v1 = bbox(bulge_points(pr.outer))
        cen = pr.frame.to_world([[(u0 + u1) / 2, (v0 + v1) / 2, pr.w0]])[0] + bex["B"]
        at = _to_sheet(cen, right, upv, s2, dx2, dy2)
        _callout(sh, at, (at[0] + 38, at[1] - 30), "2 pairs of hook plates")

    # block A parts apart (bottom left)
    parts_a = [pt for pt in parts if pt.block == "A"]
    offs = [tuple(np.asarray(pt.explode) - bex["A"]) for pt in parts_a]
    vis, _ = project(parts_a, vd, offsets=offs, hidden=False)
    s3, dx3, dy3 = _fit(vis, (30, 60, 220, 138))
    _place(sh, vis, s3, dx3, dy3, "VISIBLE")
    sh.text("FRONT WEDGE A, PARTS APART (NTS) — B and C are built the same way", (18, 52), h=2.6)
    for pt, off in zip(parts_a, offs):
        at = _to_sheet(_part_anchor(pt) + np.asarray(off), right, upv, s3, dx3, dy3)
        label = pt.code if not pt.code.startswith(("T-", "HP-", "F-")) else {"T": "carpet", "HP": "plates", "F": "pads"}[pt.code.split("-")[0]]
        _callout(sh, at, (at[0] + 9, at[1] + 7), label, h=2.1)

    legend = [
        "HOW THE BLOCKS LOCK",
        "C sits on B's lid on anti-slip pads; a stopper cleat on the lid",
        "fits a slot in C's underside, so C cannot slide off (lift to remove).",
        "A hooks onto B: 2 pairs of interlocking plates, recessed flush;",
        "lower A down next to B to lock, lift it to release.",
        "All three blocks stand on 3 mm anti-slip pads.",
        "Carry each block by its hand-hold slots (front and rear).",
    ]
    for i, t_ in enumerate(legend):
        sh.text(t_, (246, 128 - i * 4.6), h=2.6 if i == 0 else 2.2)
    sh.frame(n, total, "NTS", f"openings: {p.opening_side}")
    return sh


def _detail_stopper(sh: Sheet, d, ox, oy):
    """Section along the ramp at the rear of B and C: stopper cleat in the slot of C's underside (2:1)."""
    k = 2.0
    tp, hs, pad, c = d.tp, d.stop_height, d.pad, 1.0
    W_ = 40.0
    X = lambda x: ox + x * k  # noqa: E731
    Y = lambda z: oy + z * k  # noqa: E731
    sh.poly([(X(0), Y(-tp)), (X(W_), Y(-tp)), (X(W_), Y(0)), (X(0), Y(0))], "VISIBLE", True)          # B lid
    xs1 = W_ - tp - c
    xs0 = xs1 - tp
    sh.poly([(X(xs0), Y(0)), (X(xs1), Y(0)), (X(xs1), Y(hs)), (X(xs0), Y(hs))], "VISIBLE", True)      # cleat
    hatch = sh.msp.add_hatch(color=250, dxfattribs={"layer": "POCKET"})
    hatch.paths.add_polyline_path([(X(xs0), Y(0)), (X(xs1), Y(0)), (X(xs1), Y(hs)), (X(xs0), Y(hs))], is_closed=True)
    sh.poly([(X(W_ - tp), Y(pad)), (X(W_), Y(pad)), (X(W_), Y(pad + 30)), (X(W_ - tp), Y(pad + 30))], "VISIBLE", True)  # C back
    sh.poly([(X(0), Y(pad)), (X(xs0 - c), Y(pad)), (X(xs0 - c), Y(pad + tp)), (X(0), Y(pad + tp))], "VISIBLE", True)   # C bottom
    sh.text("B LID", (X(1), Y(-tp) + 2), h=2.0)
    sh.text("C BOTTOM", (X(1), Y(pad) + 2), h=2.0)
    sh.text("C BACK", (X(W_) + 2, Y(pad + 24)), h=2.0)
    sh.vdim((X(xs0), Y(0)), (X(xs0), Y(hs)), X(xs0) - 4, dimlfac=1 / k)
    sh.hdim((X(xs0), Y(hs)), (X(xs1), Y(hs)), Y(pad + 30) + 6, dimlfac=1 / k)
    sh.text("DETAIL 1 — STOPPER CLEAT (2:1)", (ox, oy - tp * k - 14), h=2.6)
    sh.text(f"Cleat {tp:g} × {hs:g} glued + screwed on B's lid, {c:g} mm clear", (ox, oy - tp * k - 18.5), h=2.0)
    sh.text(f"all round in C's slot; C stands {pad:g} mm up on its pads.", (ox, oy - tp * k - 22), h=2.0)


def _detail_plates(sh: Sheet, d, ox, oy):
    """Section through A's back panel and B's front panel at a hook plate (1:2)."""
    k = 0.5
    t, ph, pd = d.tp * k, PLATE[1] * k, PLATE[2] * k
    hgt = 90 * k * 1.4
    sh.poly([(ox, oy), (ox + t, oy), (ox + t, oy + hgt), (ox, oy + hgt)], "VISIBLE", True)             # A back
    sh.poly([(ox + t, oy), (ox + 2 * t, oy), (ox + 2 * t, oy + hgt), (ox + t, oy + hgt)], "VISIBLE", True)  # B front
    zc = oy + hgt / 2
    sh.poly([(ox + t - pd, zc - ph / 2), (ox + t, zc - ph / 2), (ox + t, zc + ph / 2), (ox + t - pd, zc + ph / 2)], "VISIBLE", True)
    sh.poly([(ox + t, zc - ph / 2), (ox + t + pd, zc - ph / 2), (ox + t + pd, zc + ph / 2), (ox + t, zc + ph / 2)], "VISIBLE", True)
    for x0_ in (ox + t - pd, ox + t):                      # the two plate halves, filled
        hatch = sh.msp.add_hatch(color=250, dxfattribs={"layer": "POCKET"})
        hatch.paths.add_polyline_path([(x0_, zc - ph / 2), (x0_ + pd, zc - ph / 2), (x0_ + pd, zc + ph / 2),
                                       (x0_, zc + ph / 2)], is_closed=True)
    ax_ = ox + t / 2                                        # "lower A" arrow
    sh.line((ax_, oy + hgt + 14), (ax_, oy + hgt + 6), "VISIBLE")
    sh.line((ax_, oy + hgt + 6), (ax_ - 1.5, oy + hgt + 9), "VISIBLE")
    sh.line((ax_, oy + hgt + 6), (ax_ + 1.5, oy + hgt + 9), "VISIBLE")
    sh.text("lower A to lock", (ax_ + 3, oy + hgt + 11), h=2.0)
    sh.text("A", (ox + t / 2, oy - 3.5), h=2.4, align=TextEntityAlignment.MIDDLE_CENTER)
    sh.text("B", (ox + 1.5 * t, oy - 3.5), h=2.4, align=TextEntityAlignment.MIDDLE_CENTER)
    sh.vdim((ox + 2 * t, zc - ph / 2), (ox + 2 * t, zc + ph / 2), ox + 2 * t + 8, dimlfac=2)
    sh.text("DETAIL 2 — HOOK PLATES (1:2)", (ox - 6, oy - 14), h=2.6)
    sh.text(f"Plate pair {PLATE[0]:g}×{PLATE[1]:g}, recessed {PLATE[2]:g} mm", (ox - 6, oy - 18.5), h=2.0)
    sh.text("into A's back and B's front.", (ox - 6, oy - 22), h=2.0)


def _detail_carpet(sh: Sheet, p, d, ox, oy):
    """Section across the walking surface at a side panel: carpet between the side rails (1:1)."""
    ts, td, c, lip = d.ts, d.td, d.carpet, p.side_lip
    length = 70.0
    sh.text("DETAIL 3 — ANTI-SLIP CARPET (1:1)", (ox, oy - 14), h=2.6)
    # side panel (left) with the walking board housed into it
    sh.poly([(ox, oy - 10), (ox + ts, oy - 10), (ox + ts, oy + td + lip), (ox, oy + td + lip)], "VISIBLE", True)
    sh.poly([(ox + ts - d.dado, oy), (ox + length, oy), (ox + length, oy + td), (ox + ts - d.dado, oy + td)], "VISIBLE", True)
    if p.tread != "carpet":
        sh.text("Bare wood (no carpet).", (ox, oy - 18.5), h=2.0)
        return
    top = oy + td
    sh.poly([(ox + ts + 1, top), (ox + length, top), (ox + length, top + c), (ox + ts + 1, top + c)], "VISIBLE", True)
    hatch = sh.msp.add_hatch(color=250, dxfattribs={"layer": "POCKET"})
    hatch.paths.add_polyline_path([(ox + ts + 1, top), (ox + length, top), (ox + length, top + c), (ox + ts + 1, top + c)],
                                  is_closed=True)
    sh.vdim((ox + length, top), (ox + length, top + c), ox + length + 6, dimlfac=1)
    sh.vdim((ox, top), (ox, oy + td + lip), ox - 6, dimlfac=1)
    sh.text(f"Ribbed carpet {c:g} mm, glued; ends stapled, trimmed flush;", (ox, oy - 18.5), h=2.0)
    sh.text(f"one piece per wedge over slope + landing, {lip - c:g} mm rail above it.", (ox, oy - 22), h=2.0)


def parts_list_sheet(design: Design, bom: Bom, n: int, total: int) -> Sheet:
    sh = Sheet("Parts list, assembly & details", design, None)
    p, d = design.params, design.derived
    rows = []
    for ln in bom.lines:
        size = ""
        if ln.length:
            size = f"{ln.length:g}" + (f" × {ln.width:g}" if ln.width else "")
        rows.append([str(ln.item), ln.part_no, ln.description[:46], f"{ln.qty:g}", size, ln.spec[:16]])
    cols = [("ITEM", 9), ("PART", 13), ("DESCRIPTION", 78), ("QTY", 10), ("SIZE (mm)", 28), ("SPEC", 24)]
    row_h = min(4.4, 122 / (len(rows) + 1))
    sh.text("PARTS LIST", (FRAME + 5, A3[1] - FRAME - 6), h=2.8)
    sh.table(FRAME + 5, A3[1] - FRAME - 9, cols, rows, row_h=row_h, h=min(1.9, row_h * 0.62))

    steps = [
        "ASSEMBLY — each block",
        "1. Sand all parts 180 grit, break the edges R2.",
        "2. Lay one side panel inner face up, glue its housings and fit",
        "    bottom, back / front, slope board, top flat or lid.",
        "3. Glue the second side panel on; clamp square 1 h, wipe glue.",
        f"4. Finish: {p.finish}, 2 coats.",
        ("5. Glue the carpet on each wedge (slope + landing, ribs across)," if p.tread == "carpet" else "5. (no carpet)"),
        "    staple the ends, trim flush with a sharp knife." if p.tread == "carpet" else "",
        "HARDWARE",
        "6. Glue and screw the stopper cleat on B's lid (see detail 1).",
        "7. Screw the hook plates into the recesses of A and B" if p.hook_plates else "7. (no hook plates)",
        "    (A's halves 2 mm higher so A rests on its pads)." if p.hook_plates else "",
        "8. Stick 4 foot pads under each block (A, B and C)." if p.foot_pads else "8. (no foot pads)",
        "SET-UP",
        ("9. Place B against the bed. Lower A onto B so the plates" if p.layout != "L" else
         f"9. Stand B end-on to the bed. Stand A beside B, its back against"),
        ("    engage. Lower C onto B's lid over the stopper cleat." if p.layout != "L" else
         f"    B's {p.bed_side} side, flush with B's front; lower it so the plates engage."),
        "    Lower C onto B's lid over the stopper cleat." if p.layout == "L" else "",
    ]
    for i, t_ in enumerate([s_ for s_ in steps if s_]):
        bold = t_.isupper() or t_.startswith("ASSEMBLY")
        sh.text(t_, (196, A3[1] - FRAME - 6 - i * 4.7), h=2.6 if bold else 2.2)

    # fastener schedule (every screw, pad and staple, by block)
    fs = design.fasteners
    if fs:
        grouped: dict[tuple, list] = {}
        for f in fs:                                  # one row per block, fastener and size
            g = grouped.setdefault((f.block, f.fastener, f.size), [[], 0])
            tgt = f.joint.split("→")[-1].strip().split(" ")[0] if "→" in f.joint else f.joint
            if tgt not in g[0]:
                g[0].append(tgt)
            g[1] += f.qty
        rows = []
        for (blk, kind, size), (tg, q) in grouped.items():
            if "plate fixing" in kind:
                label = "Screw, hook-plate halves"
            elif "stopper" in kind:
                label = "Screw, stopper cleat → lid"
            elif "screw" in kind.lower():
                label = "Screw, side panels → " + ", ".join(tg)
            elif "pad" in kind.lower():
                label = "Anti-slip foot pads"
            else:
                label = f"{kind}s, carpet ends"
            rows.append([blk, label[:46], size, str(q)])
        cols = [("BLK", 9), ("JOINT", 82), ("SIZE (mm)", 22), ("QTY", 10)]
        y_top = A3[1] - FRAME - 6 - (len([s_ for s_ in steps if s_]) + 0.6) * 4.7
        rh = min(3.6, (y_top - 120) / (len(rows) + 2))
        sh.text("FASTENER SCHEDULE", (196, y_top), h=2.6)
        sh.table(196, y_top - 2.5, cols, rows, row_h=rh, h=min(1.9, rh * 0.62))
    _detail_stopper(sh, d, 26, 78)
    _detail_plates(sh, d, 132, 70)
    _detail_carpet(sh, p, d, 216, 76)
    sh.frame(n, total, "AS SHOWN")
    return sh


def layout_sheet(design: Design, parts: list[Part3D], n: int, total: int) -> Sheet:
    """Room layout: plan of the ramp beside the sample bed with the clearances, plus a 3D view."""
    p, d = design.params, design.derived
    fp = footprint(p)
    room = arranged(parts, p) + bed_parts(p)
    bx0, by0, bx1, by1 = fp.bed
    X0, Y0 = min(bx0, fp.x0) - 150, min(by0, fp.y0) - 150
    X1, Y1 = max(bx1 + HEADBOARD[0], fp.x1) + 150, max(by1, fp.y1) + 150
    den = _pick_scale(215, 190, X1 - X0, Y1 - Y0)
    s_ = 1 / den
    sh = Sheet("Room layout", design, den)
    ox, oy = 30 - X0 * s_, 75 - Y0 * s_
    vis, _ = project(room, (0, 0, -1), up=(0, 1, 0), hidden=False)
    _place(sh, vis, s_, ox, oy, "VISIBLE")
    P = lambda x, y: (ox + x * s_, oy + y * s_)  # noqa: E731
    sh.text("PLAN (from above)", (30, 70 - 4), h=2.8)
    side_edge = p.bed_edge == "side"
    if p.layout == "straight, alongside":
        y_dim = oy + (min(by0, fp.y0) * s_) - 8
        if side_edge:
            sh.hdim(P(bx0, fp.y0), P(fp.x0, fp.y0), y_dim)
        sh.hdim(P(fp.x0, fp.y0), P(fp.x1, fp.y0), y_dim)
        if side_edge and fp.head_space > 0:
            sh.hdim(P(fp.x1, fp.y0), P(bx1, fp.y0), y_dim)
        sh.vdim(P(fp.x0, fp.y0), P(fp.x0, fp.y1), ox + fp.x0 * s_ - 10)
    else:
        x_dim = ox + min(fp.x0, bx0) * s_ - 10
        if side_edge:                  # gap between the bed's foot and the ramp
            if fp.head_sign > 0:
                sh.vdim(P(fp.x0, by0), P(fp.x0, fp.y0), x_dim)
            else:
                sh.vdim(P(fp.x0, fp.y1), P(fp.x0, by1), x_dim)
        sh.vdim(P(fp.x0, fp.y0), P(fp.x0, fp.y1), x_dim)
        sh.hdim(P(fp.x0, fp.y0), P(fp.x1, fp.y0), oy + min(by0, fp.y0) * s_ - 8)
    tf = block_transforms(p)
    for b in design.blocks:
        R, t = tf[b.code]
        cx = b.origin[0] + b.length * {"A": 0.55, "B": 0.3, "C": 0.75}[b.code]
        c = R @ np.array([cx, p.width * 0.5, 0.0]) + t
        at = P(c[0], c[1])
        sh.msp.add_circle(at, 3.4, dxfattribs={"layer": "BALLOON"})
        sh.text(b.code, at, h=2.8, align=TextEntityAlignment.MIDDLE_CENTER, layer="BALLOON")
    sh.text("BED", P((bx0 + bx1) / 2, (by0 + by1) / 2), h=3.2, align=TextEntityAlignment.MIDDLE_CENTER)

    if p.layout == "straight, alongside":         # look from the room side, towards the bed
        vy = 1.25 if p.bed_side == "left" else -1.25
    else:                                          # look from the foot end of the bed towards its head
        vy = 1.25 * fp.head_sign if fp.bed_axis == "y" else (1.25 if p.bed_side == "left" or p.layout != "L" else -1.25)
    vd = (1.0, vy, -0.85)
    vis, _ = project(room, vd, hidden=False)
    sc, dx, dy = _fit(vis, (262, 120, 404, 270))
    _place(sh, vis, sc, dx, dy, "VISIBLE")
    sh.text("WITH THE SAMPLE BED (NTS)", (262, 113), h=2.8)

    diff = d.finished_height - p.bed_height
    notes = [
        "Arrangement: " + arrangement_text(p),
        f"Along the bed {fp.along_bed:g} mm, into the room {fp.into_room:g} mm.",
        f"Overall ramp length (A + B) {p.front_length + p.rear_length:g} mm.",
        (f"Low end kept {p.foot_clearance:g} mm back from the foot of the bed," if side_edge else
         "Centred on the foot end of the bed."),
        "so nobody kicks it walking round the corner." if side_edge else "",
        f"Top landing with pads and carpet {d.finished_height:g} mm; mattress top {p.bed_height:g} mm "
        f"({'level' if abs(diff) < 10 else f'{abs(diff):.0f} mm ' + ('above' if diff > 0 else 'below')}).",
        "The bed is a sample for checking the fit; it is not part of the order.",
    ]
    if p.layout == "L":
        notes.insert(2, f"A stands beside B, its back against B's {p.bed_side} side (hook plates there).")
        notes.insert(3, "The dog steps across from A's landing onto C's toe (no rail there) and turns up C.")
    notes = [t_ for t_ in notes if t_]
    for i, t_ in enumerate(notes):
        sh.text(t_, (262, 100 - i * 4.4), h=2.1)
    sh.frame(n, total, _scale_text(den))
    return sh


def _draw_flat(sh: Sheet, part: FlatPart, ox: float, oy: float, s: float) -> None:
    tmp = ezdxf.new()
    draw_part(tmp.modelspace(), part, label=False, grain=True)
    fills = []
    for e in tmp.modelspace():
        layer = e.dxf.layer
        if e.dxftype() == "LWPOLYLINE":
            pts = [(ox + x * s, oy + y * s, b) for x, y, b in e.get_points("xyb")]
            if layer.startswith("POCKET"):
                fills.append(pts)
                continue
            sh.msp.add_lwpolyline(pts, format="xyb", close=e.closed, dxfattribs={"layer": "VISIBLE"})
        elif e.dxftype() == "CIRCLE":
            c = e.dxf.center
            sh.msp.add_circle((ox + c.x * s, oy + c.y * s), max(e.dxf.radius * s, 0.35), dxfattribs={"layer": "VISIBLE"})
        elif e.dxftype() == "LINE":
            a, b = e.dxf.start, e.dxf.end
            lay = "CENTER" if layer == "BEVEL_NOCUT" else "TEXT"
            sh.line((ox + a.x * s, oy + a.y * s), (ox + b.x * s, oy + b.y * s), lay)
    for pts in fills:               # pockets: light grey solid fill + thin outline (drawn under the profile)
        hatch = sh.msp.add_hatch(color=254, dxfattribs={"layer": "POCKET"})
        hatch.paths.add_polyline_path(pts, is_closed=True)
        sh.msp.add_lwpolyline(pts, format="xyb", close=True, dxfattribs={"layer": "POCKET"})


def _wrap(text: str, width: int) -> list[str]:
    out, line = [], ""
    for word in text.split():
        if len(line) + len(word) + 1 > width:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    if line:
        out.append(line)
    return out


def _part_slot(sh: Sheet, design: Design, part: FlatPart, item: int, y0: float, y1: float) -> None:
    """One part in a horizontal band of the sheet: drawing on the left, info on the right."""
    p, d = design.params, design.derived
    w, h = part.size
    box_w, box_h = 236.0, (y1 - y0) - 34
    den = _pick_scale(box_w, box_h, w, h)
    s = 1 / den
    ox = 34.0 + (box_w - w * s) / 2
    oy = y0 + 18 + (box_h - h * s) / 2
    _draw_flat(sh, part, ox, oy, s)
    P = lambda x, y: (ox + x * s, oy + y * s)  # noqa: E731
    sh.hdim(P(0, 0), P(w, 0), oy - 9, dimlfac=den)
    sh.vdim(P(w, 0), P(w, h), ox + w * s + 8, dimlfac=den)
    if part.cutouts:
        cx0, cy0, cx1, cy1 = bbox(bulge_points(part.cutouts[0]))
        yb = oy + cy0 * s + 5
        sh.hdim(P(0, cy0), P(cx0, cy0), yb, dimlfac=den)
        sh.hdim(P(cx0, cy0), P(cx1, cy0), yb, dimlfac=den)
        sh.vdim(P(0, 0), P(0, cy0), ox - 8, dimlfac=den)
        sh.vdim(P(0, cy0), P(0, cy1), ox - 8, dimlfac=den)
    grooves = sorted([pk for pk in part.pockets if pk.note == "groove"], key=lambda pk: bbox(bulge_points(pk.loop))[0])
    if grooves:
        g0 = bbox(bulge_points(grooves[0].loop))
        sh.hdim(P(0, h), P(g0[0], h), oy + h * s + 6, dimlfac=den)
        if len(grooves) > 1:
            g1 = bbox(bulge_points(grooves[1].loop))
            sh.hdim(P(g0[0], h), P(g1[0], h), oy + h * s + 6, dimlfac=den)

    # info column
    x = 286.0
    lines = [(f"ITEM {item} · {part.code} — {part.name}", 2.6), (f"Qty {part.qty} · scale {_scale_text(den)}", 2.2),
             (f"{part.thickness:g} mm {part.material}", 2.2),
             (f"Cut size {w:.1f} × {h:.1f} · area {part.area_m2:.3f} m²", 2.2),
             ("Grain along the length (arrow).", 2.2)]
    for op in part.ops[1:]:
        lines += [(ln, 2.1) for ln in _wrap("• " + op, 52)]
    for nt in part.notes:
        lines += [(ln, 2.1) for ln in _wrap(nt, 54)]
    if part.pockets:
        lines.append(("Grey = pocket, face shown (see depths above).", 2.1))
    for i, (t_, hh) in enumerate(lines):
        sh.text(t_, (x, y1 - 8 - i * 4.0), h=hh)
    if part.holes and len(part.holes) <= 8:
        rows = [[f"H{i + 1}", f"{hl.x:.1f}", f"{hl.y:.1f}", f"Ø{hl.dia:g}" + (f"×{hl.depth:g}" if hl.depth else " thru")]
                for i, hl in enumerate(part.holes)]
        sh.table(x, y1 - 10 - len(lines) * 4.0, [("HOLE", 11), ("X", 16), ("Y", 16), ("SIZE", 26)], rows, row_h=3.8, h=1.8)
    sh.line((FRAME, y0), (A3[0] - FRAME, y0), "TABLE")


def part_sheets(design: Design, start: int, total: int) -> list[Sheet]:
    flats = design.flats
    sheets = []
    for k in range(0, len(flats), 2):
        pair = flats[k:k + 2]
        sh = Sheet("Part details — " + " · ".join(f.code for f in pair), design, None)
        bands = [(160.0, A3[1] - FRAME), (50.0, 160.0)]
        for (y0, y1), f in zip(bands, pair):
            _part_slot(sh, design, f, flats.index(f) + 1, y0, y1)
        sh.frame(start + len(sheets), total, "AS SHOWN")
        sheets.append(sh)
    return sheets


def nesting_sheet(design: Design, nesting: Nesting, si: int, n: int, total: int) -> Sheet:
    p = design.params
    den = _pick_scale(390, 200, p.sheet_length, p.sheet_width)
    s = 1 / den
    sh = Sheet(f"Nesting {si + 1} of {nesting.sheets}", design, den)
    ox, oy = 18.0, 64.0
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
            target = "POCKET" if lay.startswith("POCKET") else ("SHEET_NOCUT" if lay == "SHEET_NOCUT" else "VISIBLE")
            sh.msp.add_lwpolyline(pts, format="xyb", close=e.closed, dxfattribs={"layer": target})
        elif e.dxftype() == "CIRCLE":
            c = e.dxf.center
            sh.msp.add_circle((ox + c.x * s, oy + c.y * s), max(e.dxf.radius * s, 0.3), dxfattribs={"layer": "VISIBLE"})
        elif e.dxftype() == "LINE":
            a, b = e.dxf.start, e.dxf.end
            sh.line((ox + a.x * s, oy + a.y * s), (ox + b.x * s, oy + b.y * s),
                    "CENTER" if e.dxf.layer == "BEVEL_NOCUT" else "TEXT")
        elif e.dxftype() == "TEXT":
            ins = e.dxf.align_point if e.dxf.hasattr("align_point") else e.dxf.insert
            sh.text(e.dxf.text, (ox + ins.x * s, oy + ins.y * s), h=max(1.8, e.dxf.height * s),
                    align=TextEntityAlignment.MIDDLE_CENTER, rot=e.dxf.rotation)
    sh.hdim((ox, oy), (ox + p.sheet_length * s, oy), oy - 10)
    sh.vdim((ox + p.sheet_length * s, oy), (ox + p.sheet_length * s, oy + p.sheet_width * s), ox + p.sheet_length * s + 8)
    on = [pl for pl in nesting.placements if pl.sheet == si]
    used = sum(pl.part.area_m2 for pl in on) * 1e6 / (p.sheet_length * p.sheet_width)
    sh.text(f"Stock {p.sheet_length:g} × {p.sheet_width:g} × {nesting.thickness[si]:g} mm {material_name(p)} "
            f"(grain along the length)", (FRAME + 6, 47), h=2.4)
    sh.text(f"{len(on)} parts  ·  utilisation {used * 100:.0f}%  ·  gap {p.part_gap:g}, margin {p.sheet_margin:g}",
            (FRAME + 6, 42), h=2.4)
    sh.text("Bounding-box nesting for quoting; parts keep the grain along the stock length.", (FRAME + 6, 37), h=2.1)
    sh.text("Your CNC shop may re-nest with their own CAM.", (FRAME + 6, 33), h=2.1)
    sh.frame(n, total, _scale_text(den))
    return sh


# ----------------------------------------------------------------------------
# Rendering
# ----------------------------------------------------------------------------

def ensure_fonts() -> None:
    """Make sure ezdxf can draw text. Servers such as Vercel have no system fonts, which makes
    every text render as an empty box; matplotlib ships DejaVu fonts, so register those."""
    from ezdxf.fonts import fonts as ezfonts
    fm = ezfonts.font_manager
    if not fm.has_font("DejaVuSans.ttf"):
        fm.scan_all([os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf")])
        fm._fallback_font_name = ""     # let ezdxf pick DejaVu Sans as its fallback


_HA = {"LEFT": "left", "CENTER": "center", "RIGHT": "right"}
_VA = {"MIDDLE": "center", "TOP": "top", "BOTTOM": "bottom"}
PT_PER_MM = 72 / 25.4
CAP_HEIGHT = 0.729          # DejaVu Sans cap height / em


def _native_text(ax, text, at, h, align, rot) -> None:
    """Sheet text as real PDF text (one embedded font) instead of hundreds of glyph outlines."""
    name = align.name                       # e.g. MIDDLE_CENTER, LEFT
    v, _, hname = name.partition("_")
    ha = _HA.get(hname or v, "left")
    va = _VA.get(v, "baseline") if hname else "baseline"
    ax.text(at[0], at[1], text, fontsize=h / CAP_HEIGHT * PT_PER_MM, rotation=rot, ha=ha, va=va,
            rotation_mode="anchor", family="DejaVu Sans", color="black")


def render_pdf(sheets: list[Sheet], path: Path) -> None:
    ensure_fonts()
    matplotlib.rcParams["pdf.fonttype"] = 42          # embed the TrueType font once, keep text as text
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR,
                        line_policy=LinePolicy.ACCURATE, lineweight_scaling=1.0, min_lineweight=0.12)
    with PdfPages(path) as pdf:
        for sh in sheets:
            fig = plt.figure(figsize=(A3[0] / 25.4, A3[1] / 25.4))
            ax = fig.add_axes((0, 0, 1, 1))
            Frontend(RenderContext(sh.doc), MatplotlibBackend(ax), config=cfg).draw_layout(
                sh.msp, finalize=False, filter_func=lambda e: e.dxftype() != "TEXT")
            for t_ in sh.texts:
                _native_text(ax, *t_)
            ax.set_xlim(0, A3[0])
            ax.set_ylim(0, A3[1])
            ax.set_aspect("equal")
            ax.axis("off")
            pdf.savefig(fig)
            plt.close(fig)


def export_drawings(design: Design, parts: list[Part3D], bom: Bom, nesting: Nesting, out_dir) -> list[Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    n_parts = math.ceil(len(design.flats) / 2)
    total = 4 + n_parts + nesting.sheets
    asm = [assembly_sheet(design, parts, 1, total), iso_sheet(design, parts, 2, total),
           parts_list_sheet(design, bom, 3, total), layout_sheet(design, parts, 4, total)]
    detail = part_sheets(design, 5, total)
    nest = [nesting_sheet(design, nesting, si, 5 + n_parts + si, total) for si in range(nesting.sheets)]

    files = []
    asm[0].doc.saveas(out / "assembly_A3.dxf")
    files.append(out / "assembly_A3.dxf")
    render_pdf(asm + detail + nest, out / "drawing_set_A3.pdf")
    files.append(out / "drawing_set_A3.pdf")
    return files
