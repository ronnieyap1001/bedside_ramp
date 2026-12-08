"""Product geometry of the modular 3-block dog ramp: the single source of truth.

Assembly coordinate system (mm):
    X  along the ramp, 0 = floor tip of the front wedge, +X towards the bed end
    Y  across, 0 = right-hand outer face (standing at the floor end, facing the bed)
    Z  up, 0 = underside of the blocks (the 3 mm foot pads sit below)

Blocks:
    A  front wedge  origin (0, 0, 0)        length front_length, height h1
    B  rear box     origin (LA, 0, 0)       length rear_length,  height h1
    C  top wedge    origin (LA, 0, h1)      length rear_length,  height h2 = height - h1

Every panel is defined once and yields both its 3D solid (prisms in a frame) and its
flat CNC part, so 3D model, drawings, cut files and BOM can never disagree.
Wedge local coordinates: x along the block from its toe, z up from its underside.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .geom2d import (BPt, Pt, area, bbox, bulge_arc, bulge_arc_mid, bulge_points, ccw, circle_loop,  # noqa: F401
                     clip_convex, loop_area, loop_bbox, offset_convex, orient, poly_loop, rect_loop, region,
                     round_offset, rounded_inset, transform_loop)
from .params import NOSE, PAD, PLATE, STOP_CLEAR, Derived, RampParams, Wedge, derive, material_name
from .solids import Frame, Pocket, SolidPart, _regions, frame_xy, frame_xz, frame_yz, panel_prisms, xz_prism


class DesignError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


# ----------------------------------------------------------------------------
# data
# ----------------------------------------------------------------------------

@dataclass
class Hole:
    x: float
    y: float
    dia: float
    depth: float | None = None      # None = through
    face: str = "top"               # "top" = drilled from the face shown in the flat view


@dataclass
class FlatPocket:
    loop: list[BPt]
    depth: float
    face: str = "top"               # "top" = machined from the face shown, "back" = the other face
    note: str = ""


@dataclass
class FlatPart:
    """A part as the CNC sees it: flat, machining face up, origin at its lower-left corner.
    Grain always runs along x (the part's length)."""
    code: str
    name: str
    block: str
    thickness: float
    material: str
    outline: list[BPt]
    cutouts: list[list[BPt]] = field(default_factory=list)
    pockets: list[FlatPocket] = field(default_factory=list)
    holes: list[Hole] = field(default_factory=list)
    bevels: list[tuple[Pt, Pt]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    qty: int = 1
    grain: str = "x"

    @property
    def size(self) -> tuple[float, float]:
        x0, y0, x1, y1 = loop_bbox(self.outline)
        return x1 - x0, y1 - y0

    @property
    def area_m2(self) -> float:
        a = abs(loop_area(self.outline))
        for c in self.cutouts:
            a -= abs(loop_area(c))
        return a / 1e6

    @property
    def ops(self) -> list[str]:
        out = ["CNC profile"]
        if self.cutouts:
            out.append(f"{len(self.cutouts)} cut-out{'s' if len(self.cutouts) > 1 else ''} (opening / hand-hold)")
        for note, label in (("housing", "housings"), ("recess", "hook-plate recesses")):
            group = [pk for pk in self.pockets if pk.note == note]
            if group:
                out.append(f"{len(group)} {label} {group[0].depth:g} mm deep")
        blind = [h for h in self.holes if h.depth]
        through = [h for h in self.holes if not h.depth]
        if blind:
            out.append(f"{len(blind)} × Ø{blind[0].dia:g} holes {blind[0].depth:g} deep")
        if through:
            out.append(f"{len(through)} × Ø{through[0].dia:g} through holes")
        return out


@dataclass
class Panel:
    flat: FlatPart
    solid: SolidPart


@dataclass
class Block:
    code: str
    name: str
    kind: str                       # "wedge" / "box"
    origin: tuple[float, float]     # (x0, z0)
    length: float
    height: float
    wedge: Wedge | None
    explode: tuple[float, float, float]
    weight_kg: float = 0.0


@dataclass
class BomItem:
    code: str
    description: str
    category: str                   # Hardware / Linear / Consumable
    material: str
    spec: str
    qty: float
    unit: str
    length: float | None = None
    total: str = ""
    notes: str = ""
    cost: float | None = None


@dataclass
class Fastener:
    """One line of the fastener schedule: what holds what, with which fastener, how many."""
    block: str
    joint: str
    fastener: str
    size: str
    qty: int
    notes: str = ""


@dataclass
class Design:
    params: RampParams
    derived: Derived
    blocks: list[Block]
    panels: list[Panel]
    trims: list[SolidPart]
    hardware: list[BomItem]
    tread_pieces: int = 0
    tread_total_m: float = 0.0
    fasteners: list[Fastener] = field(default_factory=list)

    @property
    def flats(self) -> list[FlatPart]:
        return [pn.flat for pn in self.panels]

    @property
    def solids(self) -> list[SolidPart]:
        return [pn.solid for pn in self.panels] + self.trims

    @property
    def warnings(self) -> list[str]:
        return self.derived.warnings

    @property
    def errors(self) -> list[str]:
        return self.derived.errors

    def block(self, code: str) -> Block:
        return next(b for b in self.blocks if b.code == code)

    @property
    def kpis(self) -> list[tuple[str, str]]:
        d, p = self.derived, self.params
        weights = " / ".join(f"{b.weight_kg:.1f}" for b in self.blocks)
        return [
            (f"{d.front.angle_deg:.1f}° / {d.top.angle_deg:.1f}°", "Slopes (front / top)"),
            (f"{d.overall_length:g} × {p.width:g} × {d.finished_height:g}", "Overall L × W × H (mm)"),
            (f"{d.inner_width:g} mm", "Walkway width"),
            (" × ".join(f"{v:g}" for v in d.box_interior), "Box interior (mm)"),
            (f"{weights} kg", "Weight A / B / C"),
            (f"{sum(b.weight_kg for b in self.blocks):.1f} kg", "Total weight"),
        ]


# ----------------------------------------------------------------------------
# panel helpers
# ----------------------------------------------------------------------------

def _flat_view(outline, cutouts, pockets, blind, through, face):
    """Map a frame panel's (u, v) layout to the flat CNC view seen from `face` ("top"=w1 / "bottom"=w0)."""
    u0, v0, u1, v1 = loop_bbox(outline)
    mirror = face != "top"

    def fn(q):
        return ((u1 - q[0]) if mirror else (q[0] - u0), q[1] - v0)

    def tl(loop):
        return orient(transform_loop(loop, fn, mirror), True)

    fpk = [FlatPocket(tl(pk.loop), pk.depth, "top" if pk.face == face else "back", getattr(pk, "note", ""))
           for pk in pockets]
    holes = [Hole(*fn((u, v)), dia, depth, "top" if f == face else "back") for (u, v, dia, depth, f) in blind]
    holes += [Hole(*fn((u, v)), dia, None) for (u, v, dia) in through]
    return tl(outline), [tl(c) for c in cutouts], fpk, holes


def _pocket(loop, depth, face, note) -> Pocket:
    pk = Pocket(loop, depth, face)
    pk.note = note                    # carried into the flat view (housing / groove / recess / pin)
    return pk


def plate_panel(code, name, block, frame: Frame, w0, w1, outline, *, material, explode, d: Derived,
                cutouts=(), pockets=(), blind=(), through=(), face="top", notes=()) -> Panel:
    """A flat panel defined in a frame. blind: (u, v, dia, depth, face); through: (u, v, dia)."""
    cut = list(cutouts) + [circle_loop(u, v, dia / 2) for (u, v, dia) in through]
    pk = list(pockets) + [_pocket(circle_loop(u, v, dia / 2), depth, f, "pin") for (u, v, dia, depth, f) in blind]
    solid = SolidPart(code, name, "wood", panel_prisms(outline, w0, w1, frame, cut, pk), explode, block)
    fo, fc, fp, fh = _flat_view(outline, cutouts, pockets, blind, through, face)
    flat = FlatPart(code, name, block, d.tp, material, fo, fc, fp, fh, [], [n for n in notes if n])
    return Panel(flat, solid)


def slab_panel(code, name, block, origin, section, y0, y1, flat_outline, *, material, explode, d: Derived,
               flat_pockets=(), bevels=(), notes=()) -> Panel:
    """A board whose 3D shape is a side-plane section (with notches/bevels) extruded across the width."""
    solid = SolidPart(code, name, "wood", [xz_prism(poly_loop(section), [], y0, y1, origin)], explode, block)
    flat = FlatPart(code, name, block, d.tp, material, flat_outline, [], list(flat_pockets), [], list(bevels),
                    [n for n in notes if n])
    return Panel(flat, solid)


# ----------------------------------------------------------------------------
# blocks
# ----------------------------------------------------------------------------

def _overlaps(a, b, gap=0.0) -> bool:
    """Axis-aligned boxes (x0, y0, x1, y1) closer than `gap`."""
    return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


def _end_handhole(p: RampParams, d: Derived, u_mid: float, v_lo: float, v_hi: float, avoid=(), label="") -> list[BPt] | None:
    """Hand-hold slot in an end panel (front/back), centred across the width, near the top edge.
    u = across the ramp, v = up. Returns None (and a warning) if it does not fit."""
    if not p.handholds:
        return None
    hl, hh = p.handhold_length, p.handhold_height
    zc = v_hi - 25.0 - hh / 2
    box = (u_mid - hl / 2, zc - hh / 2, u_mid + hl / 2, zc + hh / 2)
    if box[1] < v_lo + 20.0 or any(_overlaps(box, a, 15.0) for a in avoid) or hl > d.inner_width - 40:
        d.warnings.append(f"No room for the hand-hold in {label}; omitted.")
        return None
    return rect_loop(*box, 0.45 * hh)


SCREW_LENGTHS = (6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 60)


def screw_dia(t: float) -> float:
    """Wood screw diameter for driving into the edge or face of a board t thick."""
    return 2.5 if t < 9 else (3.0 if t < 12 else 3.5)


def screw_length(need: float, longest: float | None = None) -> float:
    """Shortest standard length >= need (or the longest one <= `longest`)."""
    if longest is not None:
        return max([x for x in SCREW_LENGTHS if x <= longest] or [SCREW_LENGTHS[0]])
    return next((x for x in SCREW_LENGTHS if x >= need), SCREW_LENGTHS[-1])


def _screw_spots(poly: list[Pt], pitch: float, margin: float = 30.0) -> list[Pt]:
    """Evenly spaced points on the long centre line of a convex panel section (side-plane x, z)."""
    from shapely.geometry import LineString, Polygon as _Poly
    n = len(poly)
    edges = [(poly[i], poly[(i + 1) % n]) for i in range(n)]
    a, b = max(edges, key=lambda e: math.dist(*e))
    L = math.dist(a, b)
    u = ((b[0] - a[0]) / L, (b[1] - a[1]) / L)
    nv = (-u[1], u[0])
    nproj = [q[0] * nv[0] + q[1] * nv[1] for q in poly]
    nm = (min(nproj) + max(nproj)) / 2
    uproj = [q[0] * u[0] + q[1] * u[1] for q in poly]
    lo, hi = min(uproj) - 1, max(uproj) + 1
    P = lambda t: (t * u[0] + nm * nv[0], t * u[1] + nm * nv[1])  # noqa: E731
    seg = _Poly(poly).intersection(LineString([P(lo), P(hi)]))
    if seg.is_empty or seg.length < 1:
        return []
    (x0, y0), (x1, y1) = list(seg.coords)[0], list(seg.coords)[-1]
    t0, t1 = sorted((x0 * u[0] + y0 * u[1], x1 * u[0] + y1 * u[1]))
    usable = t1 - t0 - 2 * margin
    if usable <= 0:
        return [P((t0 + t1) / 2)]
    k = max(2, math.ceil(usable / pitch) + 1)
    return [P(t0 + margin + usable * i / (k - 1)) for i in range(k)]


def _cyl_y(x, z, r, y0, y1, o3):
    return xz_prism(circle_loop(x, z, r), [], y0, y1, o3)


def _side_panels(p, d, block, origin, profile, footprints, opening, explode_side, material,
                 handholes: dict | None = None, profiles: dict | None = None,
                 outer_pockets: dict | None = None, notes_by_hand: dict | None = None, skip_opening=frozenset()):
    """Right (y 0..ts) and left (y W-ts..W) side panels with housings on the inner face, plus the screws
    that hold the cross panels (glue + countersunk screws through the side panels).
    footprints: [(code, name, section, thickness)] of the cross panels housed in the sides.
    handholes / profiles / outer_pockets / notes_by_hand: per hand ("right"/"left") extras.
    Returns (panels, screw solids, fastener schedule lines)."""
    ts, W = d.ts, p.width
    o3 = (origin[0], 0.0, origin[1])
    out, screws, sched = [], [], []
    for hand, y0, y1, inner_face, ex in (("right", 0.0, ts, "bottom", (0, -explode_side, 0)),
                                         ("left", W - ts, W, "top", (0, explode_side, 0))):
        # frame_xz: w = -y, so y1 is the w0 face ("bottom") and y0 the w1 face ("top")
        prof = (profiles or {}).get(hand, profile)
        hull = ccw([(q[0], q[1]) for q in prof]) if prof is profile else profile
        housings, holes, prisms = [], [], []
        for fcode, fname, fp, ft in footprints:
            grown = offset_convex(fp, d.clearance / 2)
            clipped = clip_convex(grown, hull)
            if len(clipped) >= 3:
                housings.append(poly_loop(clipped))
            if not p.joint_screws:
                continue
            core = clip_convex(fp, hull)
            if len(core) < 3:
                continue
            dia = screw_dia(ft)
            ln = screw_length(ts - d.dado + 20)
            spots = _screw_spots(core, p.screw_pitch)
            for x, z in spots:
                holes.append((x, z, dia + 0.5))
                ys, ye = (0.0, ln) if hand == "right" else (W - ln, W)
                hy0, hy1 = (0.0, 0.6 * dia) if hand == "right" else (W - 0.6 * dia, W)
                prisms.append(_cyl_y(x, z, dia / 2, ys, ye, o3))
                prisms.append(_cyl_y(x, z, dia, hy0, hy1, o3))
            if spots:
                sched.append(Fastener(block, f"{block}1-{hand[0].upper()} side panel → {fcode} {fname.lower()}",
                                      "Countersunk wood screw", f"{dia:g} × {ln:g}", len(spots),
                                      f"Through Ø{dia + 0.5:g} CNC holes; countersink outside; plus glue"))
        has_open = opening is not None and p.opening_side in ("both", hand) and hand not in skip_opening
        cuts = ([opening] if has_open else []) + list((handholes or {}).get(hand, []))
        pk = [_pocket(h, d.dado, inner_face, "housing") for h in housings]
        outer = "top" if inner_face == "bottom" else "bottom"
        pk += [_pocket(lp, dp, outer, note) for lp, dp, note in (outer_pockets or {}).get(hand, [])]
        code = f"{block}1-{hand[0].upper()}"
        notes = ["Housings on the inner face."]
        if (handholes or {}).get(hand):
            notes.append("Hand-hold slot near the front end.")
        if holes:
            notes.append(f"Screw holes: countersink on the outer face by hand ({len(holes)} holes).")
        notes += (notes_by_hand or {}).get(hand, [])
        panel = plate_panel(code, f"Side panel {block} ({hand})", block, frame_xz(o3),
                            -y1, -y0, poly_loop(prof), material=material, explode=ex, d=d,
                            cutouts=cuts, pockets=pk, through=holes, face=inner_face, notes=notes)
        panel.flat.thickness = ts
        out.append(panel)
        if prisms:
            screws.append(SolidPart(f"S-{block}{hand[0].upper()}", f"Housing screws {block} ({hand})", "screw",
                                    prisms, ex, block))
    return out, screws, sched


def _end_panel(p, d, code, name, block, o3, x0, x1, z0, z1, *, material, explode, face, recesses=(),
               handhole=True, bevel_top: float | None = None, notes=()) -> Panel:
    """Front/back panel in the end plane (frame_yz), from z0 to z1, x0..x1 thick.
    bevel_top: if set, the outer face rises to this height (the top edge is sawn to follow the slope above)."""
    t, W = x1 - x0, p.width
    y_in0, y_in1 = d.ts - d.insert, W - d.ts + d.insert
    pw, ph, pd = PLATE
    rec_boxes = [(yc - pw / 2 - 1, zc - ph / 2 - 1, yc + pw / 2 + 1, zc + ph / 2 + 1) for yc, zc in recesses]
    rec = [_pocket(rect_loop(*b, 3.0), pd, face, "recess") for b in rec_boxes]
    cut = []
    if handhole:
        hole = _end_handhole(p, d, W / 2, z0, z1, rec_boxes, f"{name.lower()} {code}")
        if hole:
            cut.append(hole)
    notes = list(notes) + (["Hand-hold slot."] if cut else [])
    panel = plate_panel(code, name, block, frame_yz(o3), x0, x1, rect_loop(y_in0, z0, y_in1, z1),
                        material=material, explode=explode, d=d, cutouts=cut, pockets=rec, face=face, notes=notes)
    panel.flat.thickness = t
    if bevel_top is not None and bevel_top > z1 + 0.05:
        # bevelled strip on top: inner face ends at z1, outer face at bevel_top (one saw cut)
        xo, xi = (x1, x0) if face == "top" else (x0, x1)
        panel.solid.prisms.append(xz_prism(poly_loop(ccw([(xi, z1), (xo, z1), (xo, bevel_top)])), [], y_in0, y_in1, o3))
        hgt = bevel_top - z0
        span = y_in1 - y_in0
        panel.flat.outline = rect_loop(0, 0, span, hgt)
        panel.flat.bevels = [((0.0, z1 - z0), (span, z1 - z0))]
    return panel


def _carpet_piece(d: Derived, w: Wedge, y0: float, y1: float, o3, explode, code) -> tuple[SolidPart, float]:
    """Carpet glued on the slope and the landing of one wedge: one continuous piece. Returns (solid, length)."""
    A, c = w.angle_rad, d.carpet
    sA, cA = math.sin(A), math.cos(A)
    L, h = w.length, w.height
    c_top = NOSE * cA
    z_off0 = (c_top + c) / cA                       # offset slope line at x = 0
    if w.triangle:
        sec = [(0.0, NOSE), (L, h), (L, h + c / cA), (0.0, z_off0)]
        length = math.hypot(L, h - NOSE)
    else:
        x_k = (cA * (h + c) - c_top - c) / sA        # offset slope line meets the landing offset
        sec = [(0.0, NOSE), (w.x_anchor, h), (L, h), (L, h + c), (x_k, h + c), (0.0, z_off0)]
        length = w.x_anchor / cA + (L - w.x_anchor)
    g = 0.05                                       # glue line (keeps the faces from coinciding in exact CAD checks)
    sec = [(q[0], q[1] + g) for q in sec]
    solid = SolidPart(f"T-{code}", f"Anti-slip carpet on {code}", "carpet",
                      [xz_prism(poly_loop(ccw(sec)), [], y0, y1, o3)], explode, code)
    return solid, length


def wedge_block(p: RampParams, d: Derived, code: str, name: str, origin: tuple[float, float], w: Wedge,
                explode: tuple[float, float, float], *, recesses: list[tuple[float, float]] = (),
                bevel_back: bool = False, stopper_gap: float = 0.0, no_rail: tuple[str, float] | None = None,
                material: str) -> tuple[list[Panel], list[SolidPart], dict]:
    """One wedge cabinet: 2 sides, slope board, top flat (unless triangle), back, bottom.
    stopper_gap > 0: the bottom stops short of the back panel and the back panel runs down to the underside,
    leaving a slot for the stopper cleat on the block below.
    no_rail = (hand, x_end): that side panel stops level with the slope from the toe to x_end (L arrangement:
    the dog steps across from A's landing onto C there)."""
    ts, td, tp, W, ins = d.ts, d.td, d.tp, p.width, d.insert
    L, h = w.length, w.height
    A = w.angle_rad
    sA, cA, tA = math.sin(A), math.cos(A), math.tan(A)
    m = (-sA, cA)                         # unit normal of the slope, pointing up/out
    c_top = NOSE * cA                     # m·p on the top line (passes through (0, NOSE))
    c_bot = c_top - td
    x_a = w.x_anchor
    y_in0, y_in1 = ts - ins, W - ts + ins
    ox, oz = origin
    o3 = (ox, 0.0, oz)

    def zb(x):                            # underside line of the slope board
        return NOSE - td / cA + tA * x

    ex = lambda dx=0.0, dy=0.0, dz=0.0: (explode[0] + dx, explode[1] + dy, explode[2] + dz)  # noqa: E731

    # --- sections in the side plane (local) --------------------------------
    deck = region([(m, c_top), ((-m[0], -m[1]), -c_bot), ((-1.0, 0.0), 0.0), ((0.0, -1.0), 0.0), ((1.0, 0.0), x_a)])
    top_flat = None if w.triangle else [(x_a, h - td), (L, h - td), (L, h), (x_a, h)]
    z0_back = 0.0 if stopper_gap > 0 else tp
    if w.triangle and bevel_back:      # top edge follows the slope underside (0.2 mm glue gap)
        z_back_in, z_back_out = zb(L - tp) - 0.2, zb(L) - 0.2
    else:
        z_back_in = z_back_out = (h - td) if not w.triangle else zb(L - tp)
    back = [(L - tp, z0_back), (L, z0_back), (L, z_back_out), (L - tp, z_back_in)]
    x_b0 = (tp - NOSE + td / cA) / tA + 1.0
    x_b1 = L - tp - stopper_gap
    bottom = [(x_b0, 0.0), (x_b1, 0.0), (x_b1, tp), (x_b0, tp)]

    lip = p.side_lip
    lip_v = lip / cA
    if w.triangle:
        profile = [(0.0, 0.0), (L, 0.0), (L, h + lip_v), (0.0, NOSE + lip_v)]
    else:
        x_c = (h + lip - NOSE - lip_v) / tA
        profile = [(0.0, 0.0), (L, 0.0), (L, h + lip), (x_c, h + lip), (0.0, NOSE + lip_v)]
    profile = ccw(profile)
    # L arrangement: no rail on C's side next to A's landing, so the dog can step across onto the slope
    profiles = {}
    if no_rail:
        hand, xe = no_rail
        xe = min(xe, x_a - 1.0)
        top = [(L, h + lip_v)] if w.triangle else [(L, h + lip), ((h + lip - NOSE - lip_v) / tA, h + lip)]
        profiles[hand] = ccw([(0.0, 0.0), (L, 0.0)] + top + [(xe, NOSE + lip_v + tA * xe), (xe, NOSE + tA * xe),
                                                           (0.0, NOSE)])

    hp = [((0.0, -1.0), -tp), ((1.0, 0.0), L - tp), (m, c_bot)]
    if not w.triangle:
        hp.append(((0.0, 1.0), h - td))
    cubby = region(hp)
    opening = rounded_inset(cubby, p.opening_margin, p.opening_radius) if p.opening_side != "none" else None
    if p.opening_side != "none" and opening is None:
        d.warnings.append(f"Block {code} is too small for a cabinet opening with this border; opening omitted.")

    # front hand-hold: a slot in each side panel near the toe, under the slope board
    # (a side with a cabinet opening uses the opening as its grip)
    handholes: dict[str, list] = {}
    if p.handholds:
        hl, hh = p.handhold_length, p.handhold_height
        z_lo = tp + 20.0
        x0 = max(x_b0 + 20.0, (z_lo + hh + 20.0 - NOSE + td / cA) / tA)
        fits = x0 + hl <= L - tp - 20.0 and (w.triangle or z_lo + hh <= h - td - 20.0)
        for hand in ("right", "left"):
            if opening is not None and p.opening_side in ("both", hand):
                continue
            if fits:
                handholes[hand] = [rect_loop(x0, z_lo, x0 + hl, z_lo + hh, 0.45 * hh)]
            else:
                d.warnings.append(f"Block {code} is too short for a front hand-hold in the {hand} side panel; omitted.")

    panels: list[Panel] = []
    trims: list[SolidPart] = []
    info = {"profile": profile, "deck": deck, "top_flat": top_flat, "back": back, "bottom": bottom, "x_b0": x_b0,
            "opening": opening, "handholes": handholes}
    footprints = [(f"{code}2", "Slope board", deck, td), (f"{code}4", "Back panel", back, tp),
                  (f"{code}5", "Bottom", bottom, tp)] + ([(f"{code}3", "Top flat", top_flat, td)] if top_flat else [])
    side_notes = {}
    if no_rail:
        side_notes[no_rail[0]] = [f"No rail over the first {no_rail[1]:.0f} mm of the slope (L arrangement): "
                                  f"the dog steps across from A's landing here."]
    sp, scr, sched = _side_panels(p, d, code, origin, profile, footprints, opening, 0.45 * W, material, handholes,
                                  profiles, None, side_notes)
    panels += sp
    trims += scr
    info["fasteners"] = sched

    # slope board: floor-level toe bevel and plumb top bevel
    S = x_a / cA                                          # top line length
    P0 = (0.0, NOSE)
    svals = [(q[0] - P0[0]) * cA + (q[1] - P0[1]) * sA for q in deck]
    s_min, s_max = min(svals), max(svals)
    blank = s_max - s_min
    span = d.span
    bevel_lines = [((-s_min, 0.0), (-s_min, span)), ((S - s_min, 0.0), (S - s_min, span))]
    panels.append(slab_panel(
        f"{code}2", f"Slope board {code}", code, o3, deck, y_in0, y_in1, rect_loop(0, 0, blank, span),
        material=material, explode=ex(dz=110), d=d, bevels=bevel_lines,
        notes=[f"Saw bevels: lower end cut level with the floor, upper end plumb (both {w.angle_deg:.1f}° to the face)."]))
    panels[-1].flat.thickness = td
    if top_flat:
        panels.append(slab_panel(
            f"{code}3", f"Top flat {code}", code, o3, top_flat, y_in0, y_in1, rect_loop(0, 0, L - x_a, span),
            material=material, explode=ex(dz=150), d=d))
        panels[-1].flat.thickness = td

    # anti-slip carpet: one piece over the slope and the landing, between the side panels
    if p.tread == "carpet":
        solid, length = _carpet_piece(d, w, ts + 1.0, W - ts - 1.0, o3, ex(dz=190), code)
        trims.append(solid)
        info["carpet"] = (length, W - 2 * ts - 2.0)

    # back panel (end plane): hook-plate recesses, hand-hold, bevelled top on a triangle
    panels.append(_end_panel(p, d, f"{code}4", f"Back panel {code}", code, o3, L - tp, L, z0_back, z_back_in,
                             material=material, explode=ex(dx=120), face="top", recesses=recesses,
                             bevel_top=z_back_out if z_back_out > z_back_in else None,
                             notes=(["Hook-plate recesses on the outer (rear) face."] if recesses else [])
                             + ([f"Saw bevel along the top edge ({w.angle_deg:.1f}°)."] if z_back_out > z_back_in else [])
                             + (["Runs down to the underside: the stopper cleat on the box lid bears on it."]
                                if stopper_gap > 0 else [])))

    # bottom panel
    panels.append(slab_panel(f"{code}5", f"Bottom {code}", code, o3, bottom, y_in0, y_in1,
                             rect_loop(0, 0, x_b1 - x_b0, span), material=material, explode=ex(dz=-90), d=d,
                             notes=["Rear edge locates on the stopper cleat of the box below."] if stopper_gap > 0 else []))
    panels[-1].flat.thickness = tp
    return panels, trims, info


def box_block(p: RampParams, d: Derived, code: str, name: str, origin: tuple[float, float], L: float, h: float,
              explode: tuple[float, float, float], *, recesses: list[tuple[float, float]] = (),
              side_recesses: tuple[str, list[tuple[float, float]]] | None = None,
              material: str) -> tuple[list[Panel], list[SolidPart], dict]:
    """The rear box cabinet: 2 sides, lid, bottom, front (hook-plate recesses), back; hand-holds front and rear.
    side_recesses = (hand, [(x, z)]): L arrangement, A's back stands against that side panel, which takes the
    hook plates (and no cabinet opening)."""
    ts, tp, W, ins = d.ts, d.tp, p.width, d.insert
    y_in0, y_in1 = ts - ins, W - ts + ins
    ox, oz = origin
    o3 = (ox, 0.0, oz)
    span = d.span

    def ex(dx=0.0, dy=0.0, dz=0.0):
        return (explode[0] + dx, explode[1] + dy, explode[2] + dz)

    lid = [(0.0, h - tp), (L, h - tp), (L, h), (0.0, h)]
    bottom = [(0.0, 0.0), (L, 0.0), (L, tp), (0.0, tp)]
    front = [(0.0, tp), (tp, tp), (tp, h - tp), (0.0, h - tp)]
    back = [(L - tp, tp), (L, tp), (L, h - tp), (L - tp, h - tp)]
    profile = [(0.0, 0.0), (L, 0.0), (L, h), (0.0, h)]
    opening = (rounded_inset([(tp, tp), (L - tp, tp), (L - tp, h - tp), (tp, h - tp)], p.opening_margin, p.opening_radius)
               if p.opening_side != "none" else None)
    if p.opening_side != "none" and opening is None:
        d.warnings.append(f"Block {code} is too small for a cabinet opening with this border; opening omitted.")

    outer_pk, side_notes, skip = {}, {}, set()
    if side_recesses:
        hand, pts = side_recesses
        pw, ph, pd = PLATE
        outer_pk[hand] = [(rect_loop(xc - pw / 2 - 1, zc - ph / 2 - 1, xc + pw / 2 + 1, zc + ph / 2 + 1, 3.0), pd,
                           "recess") for xc, zc in pts]
        side_notes[hand] = ["Hook-plate recesses on the outer face (L arrangement: A's back stands against it)."]
        skip = {hand}
        if opening is not None and p.opening_side in ("both", hand):
            d.warnings.append(f"In the L arrangement A stands against B's {hand} side, so that side gets no cabinet "
                              f"opening.")
    panels, screws, sched = _side_panels(
        p, d, code, origin, profile,
        [(f"{code}2", "Lid", lid, tp), (f"{code}3", "Bottom", bottom, tp), (f"{code}4", "Front panel", front, tp),
         (f"{code}5", "Back panel", back, tp)], opening, 0.45 * W, material, None, None, outer_pk, side_notes, skip)
    panels.append(slab_panel(f"{code}2", f"Lid {code}", code, o3, lid, y_in0, y_in1,
                             rect_loop(0, 0, L, span), material=material, explode=ex(dz=60), d=d,
                             notes=["The stopper cleat is glued and screwed on top (see detail)."]))
    panels[-1].flat.thickness = tp
    panels.append(slab_panel(f"{code}3", f"Bottom {code}", code, o3, bottom, y_in0, y_in1,
                             rect_loop(0, 0, L, span), material=material, explode=ex(dz=-90), d=d))
    panels[-1].flat.thickness = tp
    panels.append(_end_panel(p, d, f"{code}4", f"Front panel {code}", code, o3, 0.0, tp, tp, h - tp,
                             material=material, explode=ex(dx=-120), face="bottom", recesses=recesses,
                             notes=["Hook-plate recesses on the outer (front) face."] if recesses else []))
    panels.append(_end_panel(p, d, f"{code}5", f"Back panel {code}", code, o3, L - tp, L, tp, h - tp,
                             material=material, explode=ex(dx=120), face="top"))
    return panels, screws, {"profile": profile, "opening": opening, "fasteners": sched}


# ----------------------------------------------------------------------------
# assembly
# ----------------------------------------------------------------------------

def build_design(p: RampParams) -> Design:
    d = derive(p)
    if d.errors:
        raise DesignError(d.errors)
    ts, td, tp, W = d.ts, d.td, d.tp, p.width
    LA, LB, h1, h2 = p.front_length, p.rear_length, d.h1, d.h2
    zc0 = h1 + d.pad                                   # underside of C (it stands on its pads on B's lid)
    material = material_name(p)

    exA = (-0.45 * LA, 0.0, 0.0)
    exB = (0.0, 0.0, 0.0)
    exC = (0.0, 0.0, 0.55 * h2 + 120)

    # hook plates: 2 pairs on the touching faces of A (back) and B (front; its side panel in the L)
    recesses: list[tuple[float, float]] = []
    if p.hook_plates:
        z_back_a = h1 - td if not d.front.triangle else (NOSE - td / math.cos(d.front.angle_rad)
                                                          + math.tan(d.front.angle_rad) * (LA - tp))
        zc = (tp + min(z_back_a, h1 - tp)) / 2
        if p.handholds:                                # keep the plates clear of the hand-hold near the top
            zc = min(zc, (tp + (min(z_back_a, h1 - tp) - 25 - p.handhold_height)) / 2)
        recesses = [(W / 2 - W / 4, zc), (W / 2 + W / 4, zc)]

    # L arrangement (see layout.py): A turns 90° and stands with its back against one side panel of B, its
    # landing level with C's toe. hand = B's side that A touches; bx(yc) = A's recess position along B
    l_mode = p.layout == "L"
    hand = ("right" if p.bed_side == "right" else "left") if l_mode else None
    bx = (lambda yc: W - yc) if hand == "right" else (lambda yc: yc)
    side_rec = [(bx(yc), zc) for yc, zc in recesses] if l_mode else []

    stop_gap = tp + 2 * STOP_CLEAR                     # slot in C's underside for the stopper cleat
    pa, ta, ia = wedge_block(p, d, "A", "Front wedge", (0.0, 0.0), d.front, exA, recesses=recesses, material=material)
    pb, tb, ib = box_block(p, d, "B", "Rear box", (LA, 0.0), LB, h1, exB, recesses=[] if l_mode else recesses,
                           side_recesses=(hand, side_rec) if l_mode and side_rec else None, material=material)
    pc, tc, ic = wedge_block(p, d, "C", "Top wedge", (LA, zc0), d.top, exC, bevel_back=True, stopper_gap=stop_gap,
                             no_rail=(hand, W) if l_mode else None, material=material)

    # stopper cleat on B's lid: sits in the slot between C's bottom and C's back panel, so C cannot slide
    # forwards, backwards or sideways; lift C straight up to take it off
    xs1 = LB - tp - STOP_CLEAR
    xs0 = xs1 - tp
    hs = d.stop_height
    ys0, ys1 = ts + STOP_CLEAR, W - ts - STOP_CLEAR
    stop = slab_panel("B6", "Stopper cleat B", "B", (LA, 0.0, 0.0), [(xs0, h1), (xs1, h1), (xs1, h1 + hs), (xs0, h1 + hs)],
                      ys0, ys1, rect_loop(0, 0, ys1 - ys0, hs), material=material, explode=(0.0, 0.0, 30.0), d=d,
                      notes=["Glued and screwed on B's lid; locates C (fits the slot in C's underside).",
                             "Round over the top edges R2."])
    stop.flat.thickness = tp
    pb.append(stop)

    trims = ta + tb + tc
    hardware: list[BomItem] = []
    sched: list[Fastener] = ia.get("fasteners", []) + ib.get("fasteners", []) + ic.get("fasteners", [])
    if recesses:
        pw, ph, _ = PLATE
        yb = (0.1, 2.5) if hand == "right" else (W - 2.5, W - 0.1)
        plates_a = [panel_prisms(rect_loop(yc - pw / 2, zc - ph / 2, yc + pw / 2, zc + ph / 2), LA - 2.5, LA - 0.1,
                                 frame_yz((0.0, 0.0, 0.0)))[0] for yc, zc in recesses]
        if l_mode:
            plates_b = [xz_prism(rect_loop(LA + xc - pw / 2, zc - ph / 2, LA + xc + pw / 2, zc + ph / 2), [], *yb,
                                 (0.0, 0.0, 0.0)) for xc, zc in side_rec]
        else:
            plates_b = [panel_prisms(rect_loop(yc - pw / 2, zc - ph / 2, yc + pw / 2, zc + ph / 2), 0.1, 2.5,
                                     frame_yz((LA, 0.0, 0.0)))[0] for yc, zc in recesses]
        trims.append(SolidPart("HP-A", "Hook plates (A halves)", "steel", plates_a, exA, "A"))
        trims.append(SolidPart("HP-B", "Hook plates (B halves)", "steel", plates_b, exB, "B"))
        hardware.append(BomItem("H2", "Interlocking hook plate (flush-mount panel connector), pair", "Hardware", "Steel",
                                f"{pw:g} × {ph:g} mm", len(recesses), "pair",
                                notes="Recessed 2.5 mm. Fit A's halves 2 mm higher so A rests on its feet"))
        # 4 screws per plate half, heads in the plate, into the panel behind it
        offs = [(sx * (pw / 2 - 8), sz * (ph / 2 - 10)) for sx in (-1, 1) for sz in (-1, 1)]
        for blk, panel_t in (("A", tp), ("B", ts if l_mode else tp)):
            dia = 3.0 if panel_t < 12 else 3.5
            ln = screw_length(0, longest=panel_t - 1.5)
            pr_ = []
            for (yc, zc), (xc, _) in zip(recesses, side_rec or recesses):
                for du, dz in offs:
                    if blk == "A":
                        fr = frame_yz((0.0, 0.0, 0.0))
                        pr_ += [panel_prisms(circle_loop(yc + du, zc + dz, dia / 2), LA - 0.1 - ln, LA - 0.1, fr)[0],
                                panel_prisms(circle_loop(yc + du, zc + dz, dia), LA - 0.1 - 0.6 * dia, LA - 0.1, fr)[0]]
                    elif l_mode:
                        y0 = 0.1 if hand == "right" else W - 0.1 - ln
                        hy = (0.1, 0.1 + 0.6 * dia) if hand == "right" else (W - 0.1 - 0.6 * dia, W - 0.1)
                        pr_ += [_cyl_y(LA + xc + du, zc + dz, dia / 2, y0, y0 + ln, (0.0, 0.0, 0.0)),
                                _cyl_y(LA + xc + du, zc + dz, dia, *hy, (0.0, 0.0, 0.0))]
                    else:
                        fr, w0 = frame_yz((LA, 0.0, 0.0)), 0.1
                        pr_ += [panel_prisms(circle_loop(yc + du, zc + dz, dia / 2), w0, w0 + ln, fr)[0],
                                panel_prisms(circle_loop(yc + du, zc + dz, dia), w0, w0 + 0.6 * dia, fr)[0]]
            trims.append(SolidPart(f"SP-{blk}", f"Hook plate screws {blk}", "screw", pr_, exA if blk == "A" else exB, blk))
            where = "A's back panel" if blk == "A" else (f"B's {hand} side panel" if l_mode else "B's front panel")
            sched.append(Fastener(blk, f"Hook plate halves → {where}", "Countersunk screw (plate fixing)",
                                  f"{dia:g} × {ln:g}", 4 * len(recesses), "4 per plate half; pilot Ø2 by hand"))

    # stopper cleat: 3 screws down through the cleat into B's lid
    sd = screw_dia(tp)
    sl = screw_length(0, longest=hs + tp - 1.5)
    xm = LA + (xs0 + xs1) / 2
    stop_scr = []
    for y in (ys0 + 30.0, (ys0 + ys1) / 2, ys1 - 30.0):
        stop_scr += [panel_prisms(circle_loop(xm, y, sd / 2), h1 + hs - sl, h1 + hs, frame_xy((0.0, 0.0, 0.0)))[0],
                     panel_prisms(circle_loop(xm, y, sd), h1 + hs - 0.6 * sd, h1 + hs, frame_xy((0.0, 0.0, 0.0)))[0]]
    trims.append(SolidPart("SS-B", "Stopper cleat screws", "screw", stop_scr, (0.0, 0.0, 30.0), "B"))
    sched.append(Fastener("B", "B6 stopper cleat → B2 lid", "Countersunk wood screw (stopper cleat)", f"{sd:g} × {sl:g}", 3,
                          "Pre-drill Ø2 through the cleat; countersink; plus glue"))

    # BOM lines: one per block and screw size
    groups: dict[tuple[str, str, str], int] = {}
    for fs in sched:
        key = (fs.block, fs.fastener, fs.size)
        groups[key] = groups.get(key, 0) + fs.qty
    for i, ((blk, kind, size), qty) in enumerate(sorted(groups.items())):
        joints = "; ".join(f"{fs.joint} ×{fs.qty}" for fs in sched if (fs.block, fs.fastener, fs.size) == (blk, kind, size))
        hardware.append(BomItem(f"S{i + 1}", f"{kind}, block {blk}", "Hardware", "Zinc-plated steel",
                                f"{size} mm", qty, "pc", notes=joints))
    if p.foot_pads:
        pr, pt_ = PAD
        for blk, x0, z0, L, ex in (("A", 0.0, 0.0, LA, exA), ("B", LA, 0.0, LB, exB), ("C", LA, zc0, LB, exC)):
            pads = [panel_prisms(circle_loop(x, y, pr / 2), -pt_, 0.0, frame_xy((x0, 0.0, z0)))[0]
                    for x in (40.0, L - 40.0) for y in (max(ts / 2, pr / 2 + 1), W - max(ts / 2, pr / 2 + 1))]
            trims.append(SolidPart(f"F-{blk}", f"Foot pads {blk}", "pad", pads, (ex[0], ex[1], ex[2] - 60), blk))
        hardware.append(BomItem("H4", "Anti-slip foot pad, self-adhesive rubber", "Hardware", "Rubber",
                                f"Ø{pr:g} × {pt_:g}", 12, "pc", notes="4 under each block (C's stand on B's side panels)"))
        for blk in "ABC":
            sched.append(Fastener(blk, f"Foot pads under {blk}", "Self-adhesive rubber pad", f"Ø{pr:g} × {pt_:g}", 4,
                                  "Clean and degrease before sticking"))

    carpets = [info["carpet"] for info in (ia, ic) if "carpet" in info]
    if carpets:
        trim = 20.0                                    # cut oversize, trim flush after gluing
        area = sum((ln + trim) * (wd + trim) for ln, wd in carpets) / 1e6
        for i, (blk, (ln, wd)) in enumerate(zip(("A", "C"), carpets)):
            hardware.append(BomItem(f"T{i + 1}", f"Anti-slip ribbed carpet for {blk} (slope + landing, one piece)",
                                    "Sheet goods", "Needle-punch ribbed carpet", f"{d.carpet:g} mm, {p.carpet_weight:g} g/m²",
                                    1, "pc", length=round(ln, 1), total=f"{ln + trim:.0f} × {wd + trim:.0f} mm",
                                    notes=f"Finished {ln:.0f} × {wd:.0f}; cut 20 mm oversize, glue, staple the ends, "
                                          f"trim flush. Ribs across the slope"))
        for blk in ("A", "C")[:len(carpets)]:
            sched.append(Fastener(blk, f"Carpet → {blk}2 slope board + {blk}3 landing", "Stainless staple",
                                  f"{max(8, int(d.carpet + 4))} mm", 20, "Every 40 mm across both ends, plus glue"))
        hardware.append(BomItem("T3", "Carpet (total, for ordering)", "Sheet goods", "Needle-punch ribbed carpet",
                                f"{d.carpet:g} mm", round(area, 3), "m²", total=f"{area:.2f} m²",
                                notes=f"Roll width ≥ {max(wd for _, wd in carpets) + 20:.0f} mm"))

    blocks = [Block("A", "Front wedge", "wedge", (0.0, 0.0), LA, h1, d.front, exA),
              Block("B", "Rear box", "box", (LA, 0.0), LB, h1, None, exB),
              Block("C", "Top wedge", "wedge", (LA, zc0), LB, h2, d.top, exC)]
    panels = pa + pb + pc
    density = {"wood": d.density, "carpet": p.carpet_weight / (max(d.carpet, 1e-9) * 1000), "dowel": 0.72,
               "steel": 7.85, "screw": 7.85, "pad": 1.1}
    for b in blocks:
        vol = sum(pn.solid.volume * density["wood"] for pn in panels if pn.solid.block == b.code)
        vol += sum(tr.volume * density[tr.material] for tr in trims if tr.block == b.code)
        b.weight_kg = vol / 1e6

    design = Design(p, d, blocks, panels, trims, hardware, len(carpets), sum(ln for ln, _ in carpets) / 1000,
                    sorted(sched, key=lambda fs: fs.block))
    _check_stock(design)
    if d.errors:
        raise DesignError(d.errors)
    return design


def _check_stock(design: Design) -> None:
    p, d = design.params, design.derived
    usable_l = p.sheet_length - 2 * p.sheet_margin
    usable_w = p.sheet_width - 2 * p.sheet_margin
    for f in design.flats:
        w, h = f.size
        fits = (w <= usable_l and h <= usable_w) or (not p.keep_grain and h <= usable_l and w <= usable_w)
        if not fits:
            d.errors.append(f"Part {f.code} ({w:.0f} × {h:.0f} mm) does not fit on the "
                            f"{p.sheet_length:g} × {p.sheet_width:g} stock panel.")
