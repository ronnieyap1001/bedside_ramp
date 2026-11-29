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
from .params import NOSE, PAD, PLATE, Derived, RampParams, Wedge, derive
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
            out.append("opening cut-out")
        for note, label in (("housing", "housings"), ("groove", "tread grooves"), ("recess", "hook-plate recesses")):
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
class Design:
    params: RampParams
    derived: Derived
    blocks: list[Block]
    panels: list[Panel]
    trims: list[SolidPart]
    hardware: list[BomItem]
    tread_pieces: int = 0
    tread_total_m: float = 0.0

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
    flat = FlatPart(code, name, block, d.t, material, fo, fc, fp, fh, [], [n for n in notes if n])
    return Panel(flat, solid)


def slab_panel(code, name, block, origin, section, y0, y1, flat_outline, *, material, explode, d: Derived,
               flat_pockets=(), bevels=(), notes=()) -> Panel:
    """A board whose 3D shape is a side-plane section (with notches/bevels) extruded across the width."""
    solid = SolidPart(code, name, "wood", [xz_prism(poly_loop(section), [], y0, y1, origin)], explode, block)
    flat = FlatPart(code, name, block, d.t, material, flat_outline, [], list(flat_pockets), [], list(bevels),
                    [n for n in notes if n])
    return Panel(flat, solid)


def _positions(a: float, b: float, pitch: float) -> list[float]:
    """Evenly spaced positions from a to b (centred), spacing `pitch`."""
    if b < a:
        return []
    n = int((b - a) // pitch) + 1
    start = a + ((b - a) - (n - 1) * pitch) / 2
    return [start + i * pitch for i in range(n)]


def _add(p, q, k=1.0):
    return (p[0] + k * q[0], p[1] + k * q[1])


# ----------------------------------------------------------------------------
# blocks
# ----------------------------------------------------------------------------

def _side_panels(p, d, block, origin, profile, footprints, opening, explode_side, material) -> list[Panel]:
    """Right (y 0..t) and left (y W-t..W) side panels with housings on the inner face."""
    t, W = d.t, p.width
    housings = []
    for fp in footprints:
        grown = offset_convex(fp, d.clearance / 2)
        clipped = clip_convex(grown, profile)
        if len(clipped) >= 3:
            housings.append(poly_loop(clipped))
    out = []
    for hand, y0, y1, inner_face, ex in (("right", 0.0, t, "bottom", (0, -explode_side, 0)),
                                         ("left", W - t, W, "top", (0, explode_side, 0))):
        # frame_xz: w = -y, so y1 is the w0 face ("bottom") and y0 the w1 face ("top")
        has_open = opening is not None and p.opening_side in ("both", hand)
        pk = [_pocket(h, d.dado, inner_face, "housing") for h in housings]
        code = f"{block}1-{hand[0].upper()}"
        panel = plate_panel(code, f"Side panel {block} ({hand})", block, frame_xz((origin[0], 0, origin[1])),
                            -y1, -y0, poly_loop(profile), material=material, explode=ex, d=d,
                            cutouts=[opening] if has_open else [], pockets=pk, face=inner_face,
                            notes=["Housings on the inner face."])
        out.append(panel)
    return out


def wedge_block(p: RampParams, d: Derived, code: str, name: str, origin: tuple[float, float], w: Wedge,
                explode: tuple[float, float, float], *, pins: list[tuple[float, float]] = (),
                recesses: list[tuple[float, float]] = (), bevel_back: bool = False,
                material: str) -> tuple[list[Panel], list[SolidPart], dict]:
    """One wedge cabinet: 2 sides, slope board, top flat (unless triangle), back, bottom."""
    t, W, ins = d.t, p.width, d.insert
    L, h = w.length, w.height
    A = w.angle_rad
    sA, cA, tA = math.sin(A), math.cos(A), math.tan(A)
    m = (-sA, cA)                         # unit normal of the slope, pointing up/out
    c_top = NOSE * cA                     # m·p on the top line (passes through (0, NOSE))
    c_bot = c_top - t
    x_a = w.x_anchor
    y_in0, y_in1 = t - ins, W - t + ins
    ox, oz = origin
    o3 = (ox, 0.0, oz)

    def zb(x):                            # underside line of the slope board
        return NOSE - t / cA + tA * x

    def P(s):                             # point on the slope's top line, s from the toe tip
        return (s * cA, NOSE + s * sA)

    ex = lambda dx=0.0, dy=0.0, dz=0.0: (explode[0] + dx, explode[1] + dy, explode[2] + dz)  # noqa: E731

    # --- sections in the side plane (local) --------------------------------
    deck = region([(m, c_top), ((-m[0], -m[1]), -c_bot), ((-1.0, 0.0), 0.0), ((0.0, -1.0), 0.0), ((1.0, 0.0), x_a)])
    top_flat = None if w.triangle else [(x_a, h - t), (L, h - t), (L, h), (x_a, h)]
    z_back = h - t if not w.triangle else zb(L - t)
    if w.triangle and bevel_back:      # top edge follows the slope underside (0.2 mm glue gap)
        back = [(L - t, t), (L, t), (L, zb(L) - 0.2), (L - t, zb(L - t) - 0.2)]
    else:
        back = [(L - t, t), (L, t), (L, z_back), (L - t, z_back)]
    x_b0 = (t - NOSE + t / cA) / tA + 1.0
    bottom = [(x_b0, 0.0), (L - t, 0.0), (L - t, t), (x_b0, t)]

    lip = p.side_lip
    lip_v = lip / cA
    if w.triangle:
        profile = [(0.0, 0.0), (L, 0.0), (L, h + lip_v), (0.0, NOSE + lip_v)]
    else:
        x_c = (h + lip - NOSE - lip_v) / tA
        profile = [(0.0, 0.0), (L, 0.0), (L, h + lip), (x_c, h + lip), (0.0, NOSE + lip_v)]
    profile = ccw(profile)

    hp = [((0.0, -1.0), -t), ((1.0, 0.0), L - t), (m, c_bot)]
    if not w.triangle:
        hp.append(((0.0, 1.0), h - t))
    cubby = region(hp)
    opening = rounded_inset(cubby, p.opening_margin, p.opening_radius) if p.opening_side != "none" else None
    if p.opening_side != "none" and opening is None:
        d.warnings.append(f"Block {code} is too small for a cabinet opening with this border; opening omitted.")

    panels: list[Panel] = []
    trims: list[SolidPart] = []
    info = {"profile": profile, "deck": deck, "top_flat": top_flat, "back": back, "bottom": bottom, "x_b0": x_b0,
            "opening": opening, "tread_slope": [], "tread_flat": []}
    footprints = [deck, back, bottom] + ([top_flat] if top_flat else [])
    panels += _side_panels(p, d, code, origin, profile, footprints, opening, 0.45 * W, material)

    # --- tread on the slope board and the landing -------------------------
    tw, dt = p.tread_width, p.tread_depth
    S = x_a / cA                                          # top line length
    s_lo = (t * cA - NOSE) / sA                           # from here on the board has full thickness
    s_hi = S - t * tA
    slope_pos = _positions(s_lo + tw / 2 + 10, s_hi - tw / 2 - 5, p.tread_pitch) if p.tread != "none" else []
    flat_pos = (_positions(x_a + tw / 2 + 15, L - tw / 2 - 15, p.tread_pitch)
                if (p.tread != "none" and p.tread_on_flats and not w.triangle) else [])
    info["tread_slope"], info["tread_flat"] = slope_pos, flat_pos
    grooved = p.tread in ("rubber strips", "grooves")
    g = tw + (0.2 if p.tread == "rubber strips" else 0.0)   # groove width (strip + glue clearance)
    up_eps = (m[0] * 0.5, m[1] * 0.5)
    dn = (-m[0] * dt, -m[1] * dt)

    def slope_notch(s, width, depth):
        a, b = P(s - width / 2), P(s + width / 2)
        dd = (-m[0] * depth, -m[1] * depth)
        return [_add(a, up_eps), _add(a, dd), _add(b, dd), _add(b, up_eps)]

    def flat_notch(x, width, depth):
        return [(x - width / 2, h + 0.5), (x - width / 2, h - depth), (x + width / 2, h - depth), (x + width / 2, h + 0.5)]

    def notched(section, notches):
        if not notches:
            return section
        outer, _ = _regions(poly_loop(section), [poly_loop(n) for n in notches])[0]
        return [(q[0], q[1]) for q in outer]

    # slope board: section with grooves, floor-level toe bevel and plumb top bevel
    deck_sec = notched(deck, [slope_notch(s, g, dt) for s in slope_pos] if grooved else [])
    P0 = (0.0, NOSE)
    svals = [(q[0] - P0[0]) * cA + (q[1] - P0[1]) * sA for q in deck]
    s_min, s_max = min(svals), max(svals)
    blank = s_max - s_min
    span = d.span
    gro = [FlatPocket(rect_loop(s - g / 2 - s_min, 0.0, s + g / 2 - s_min, span), dt, "top", "groove")
           for s in slope_pos] if grooved else []
    bevel_lines = [((-s_min, 0.0), (-s_min, span)), ((S - s_min, 0.0), (S - s_min, span))]
    panels.append(slab_panel(
        f"{code}2", f"Slope board {code}", code, o3, deck_sec, y_in0, y_in1, rect_loop(0, 0, blank, span),
        material=material, explode=ex(dz=110), d=d, flat_pockets=gro, bevels=bevel_lines,
        notes=[f"Saw bevels: lower end cut level with the floor, upper end plumb (both {w.angle_deg:.1f}° to the face).",
               "Grooves run through both edges (ends hidden in the side housings)." if grooved else ""]))
    if top_flat:
        flat_sec = notched(top_flat, [flat_notch(x, g, dt) for x in flat_pos] if grooved else [])
        gro_f = [FlatPocket(rect_loop(x - g / 2 - x_a, 0.0, x + g / 2 - x_a, span), dt, "top", "groove")
                 for x in flat_pos] if grooved else []
        panels.append(slab_panel(
            f"{code}3", f"Top flat {code}", code, o3, flat_sec, y_in0, y_in1, rect_loop(0, 0, L - x_a, span),
            material=material, explode=ex(dz=150), d=d, flat_pockets=gro_f,
            notes=["Grooves run through both edges." if grooved else ""]))

    # rubber strips / wooden cleats
    if p.tread in ("rubber strips", "wooden cleats"):
        strips = []
        for s in slope_pos:
            a, b = P(s - tw / 2), P(s + tw / 2)
            if p.tread == "rubber strips":
                strips.append(([_add(a, dn), _add(b, dn), b, a], y_in0, y_in1))
            else:
                upv = (m[0] * dt, m[1] * dt)
                strips.append(([a, b, _add(b, upv), _add(a, upv)], t + 1.0, W - t - 1.0))
        for x in flat_pos:
            if p.tread == "rubber strips":
                strips.append(([(x - tw / 2, h - dt), (x + tw / 2, h - dt), (x + tw / 2, h), (x - tw / 2, h)], y_in0, y_in1))
            else:
                strips.append(([(x - tw / 2, h), (x + tw / 2, h), (x + tw / 2, h + dt), (x - tw / 2, h + dt)],
                               t + 1.0, W - t - 1.0))
        if strips:
            kind = "rubber" if p.tread == "rubber strips" else "dowel"
            label = "Rubber strips" if p.tread == "rubber strips" else "Wooden cleats"
            trims.append(SolidPart(f"T-{code}", f"{label} on {code}", kind,
                                   [xz_prism(poly_loop(sec), [], y0, y1, o3) for sec, y0, y1 in strips],
                                   ex(dz=170), code))
            info["strips"] = [(y1 - y0) for _, y0, y1 in strips]

    # back panel: end plane (YZ) when it carries hook-plate recesses, else side-plane section
    if recesses:
        pw, ph, pd = PLATE
        rec = [_pocket(rect_loop(yc - pw / 2 - 1, zc - ph / 2 - 1, yc + pw / 2 + 1, zc + ph / 2 + 1, 3.0), pd, "top", "recess")
               for yc, zc in recesses]
        panels.append(plate_panel(f"{code}4", f"Back panel {code}", code, frame_yz(o3), L - t, L,
                                  rect_loop(y_in0, t, y_in1, back[2][1]), material=material, explode=ex(dx=120), d=d,
                                  pockets=rec, face="top", notes=["Hook-plate recesses on the outer (rear) face."]))
    else:
        bx = [q[1] for q in back]
        hgt = max(bx) - t
        # bevelled top edge: the bevel meets the inner face t·tan(a) below the outer top edge
        bev = [] if not (w.triangle and bevel_back) else [((0.0, hgt - t * tA), (span, hgt - t * tA))]
        panels.append(slab_panel(f"{code}4", f"Back panel {code}", code, o3, back, y_in0, y_in1,
                                 rect_loop(0, 0, span, hgt), material=material, explode=ex(dx=120), d=d, bevels=bev,
                                 notes=[f"Saw bevel along the top edge ({w.angle_deg:.1f}°)."] if bev else []))

    # bottom panel (plain, or with through holes for the stacking pins)
    if pins:
        panels.append(plate_panel(f"{code}5", f"Base {code}", code, frame_xy(o3), 0.0, t,
                                  rect_loop(x_b0, y_in0, L - t, y_in1), material=material, explode=ex(dz=-90), d=d,
                                  through=[(x, y, d.pin_dia + 0.5) for x, y in pins], face="top",
                                  notes=["Through holes receive the locating pins of the box below."]))
    else:
        panels.append(slab_panel(f"{code}5", f"Bottom {code}", code, o3, bottom, y_in0, y_in1,
                                 rect_loop(0, 0, L - t - x_b0, span), material=material, explode=ex(dz=-90), d=d))
    return panels, trims, info


def box_block(p: RampParams, d: Derived, code: str, name: str, origin: tuple[float, float], L: float, h: float,
              explode: tuple[float, float, float], *, pins: list[tuple[float, float]] = (),
              recesses: list[tuple[float, float]] = (), material: str) -> tuple[list[Panel], list[SolidPart], dict]:
    """The rear box cabinet: 2 sides, lid (pin holes), bottom, front (hook-plate recesses), back."""
    t, W, ins = d.t, p.width, d.insert
    y_in0, y_in1 = t - ins, W - t + ins
    ox, oz = origin
    o3 = (ox, 0.0, oz)
    span = d.span

    def ex(dx=0.0, dy=0.0, dz=0.0):
        return (explode[0] + dx, explode[1] + dy, explode[2] + dz)

    lid = [(0.0, h - t), (L, h - t), (L, h), (0.0, h)]
    bottom = [(0.0, 0.0), (L, 0.0), (L, t), (0.0, t)]
    front = [(0.0, t), (t, t), (t, h - t), (0.0, h - t)]
    back = [(L - t, t), (L, t), (L, h - t), (L - t, h - t)]
    profile = [(0.0, 0.0), (L, 0.0), (L, h), (0.0, h)]
    opening = (rounded_inset([(t, t), (L - t, t), (L - t, h - t), (t, h - t)], p.opening_margin, p.opening_radius)
               if p.opening_side != "none" else None)
    if p.opening_side != "none" and opening is None:
        d.warnings.append(f"Block {code} is too small for a cabinet opening with this border; opening omitted.")

    panels = _side_panels(p, d, code, origin, profile, [lid, bottom, front, back], opening, 0.45 * W, material)
    panels.append(plate_panel(f"{code}2", f"Lid {code}", code, frame_xy(o3), h - t, h,
                              rect_loop(0.0, y_in0, L, y_in1), material=material, explode=ex(dz=60), d=d,
                              blind=[(x, y, d.pin_dia + 0.2, d.pin_hole_depth, "top") for x, y in pins], face="top",
                              notes=["Blind holes for the locating pins (glued in)."] if pins else []))
    panels.append(slab_panel(f"{code}3", f"Bottom {code}", code, o3, bottom, y_in0, y_in1,
                             rect_loop(0, 0, L, span), material=material, explode=ex(dz=-90), d=d))
    if recesses:
        pw, ph, pd = PLATE
        rec = [_pocket(rect_loop(yc - pw / 2 - 1, zc - ph / 2 - 1, yc + pw / 2 + 1, zc + ph / 2 + 1, 3.0), pd, "bottom", "recess")
               for yc, zc in recesses]
        panels.append(plate_panel(f"{code}4", f"Front panel {code}", code, frame_yz(o3), 0.0, t,
                                  rect_loop(y_in0, t, y_in1, h - t), material=material, explode=ex(dx=-120), d=d,
                                  pockets=rec, face="bottom", notes=["Hook-plate recesses on the outer (front) face."]))
    else:
        panels.append(slab_panel(f"{code}4", f"Front panel {code}", code, o3, front, y_in0, y_in1,
                                 rect_loop(0, 0, span, h - 2 * t), material=material, explode=ex(dx=-120), d=d))
    panels.append(slab_panel(f"{code}5", f"Back panel {code}", code, o3, back, y_in0, y_in1,
                             rect_loop(0, 0, span, h - 2 * t), material=material, explode=ex(dx=120), d=d))
    return panels, [], {"profile": profile, "opening": opening}


# ----------------------------------------------------------------------------
# assembly
# ----------------------------------------------------------------------------

def build_design(p: RampParams) -> Design:
    d = derive(p)
    if d.errors:
        raise DesignError(d.errors)
    t, W = d.t, p.width
    LA, LB, h1, h2 = p.front_length, p.rear_length, d.h1, d.h2
    material = f"{p.species}, edge-glued solid panel"

    exA = (-0.45 * LA, 0.0, 0.0)
    exB = (0.0, 0.0, 0.0)
    exC = (0.0, 0.0, 0.55 * h2 + 120)

    # pins: in B's lid, received by C's base (B and C share the same x origin)
    xb0_c = (t - NOSE + t / math.cos(d.top.angle_rad)) / math.tan(d.top.angle_rad) + 1.0
    pins = [(x, y) for x in (xb0_c + 40.0, LB - t - 40.0) for y in (t + 40.0, W - t - 40.0)]

    # hook plates: 2 pairs on the touching faces of A (back) and B (front)
    recesses: list[tuple[float, float]] = []
    if p.hook_plates:
        z_back_a = h1 - t if not d.front.triangle else (NOSE - t / math.cos(d.front.angle_rad)
                                                         + math.tan(d.front.angle_rad) * (LA - t))
        zc = (t + min(z_back_a, h1 - t)) / 2
        recesses = [(W / 2 - W / 4, zc), (W / 2 + W / 4, zc)]

    pa, ta, ia = wedge_block(p, d, "A", "Front wedge", (0.0, 0.0), d.front, exA, recesses=recesses, material=material)
    pb, tb, ib = box_block(p, d, "B", "Rear box", (LA, 0.0), LB, h1, exB, pins=pins, recesses=recesses, material=material)
    pc, tc, ic = wedge_block(p, d, "C", "Top wedge", (LA, h1), d.top, exC, pins=pins, bevel_back=True, material=material)

    trims = ta + tb + tc
    hardware: list[BomItem] = []

    # pins (glued into B's lid, proud into C's base)
    trims.append(SolidPart("D-B", "Locating pins", "dowel",
                           [panel_prisms(circle_loop(x, y, d.pin_dia / 2), h1 - d.pin_hole_depth,
                                         h1 - d.pin_hole_depth + d.pin_length, frame_xy((LA, 0.0, 0.0)))[0]
                            for x, y in pins], exB, "B"))
    hardware.append(BomItem("H1", "Locating pin, fluted hardwood dowel", "Hardware", "Beech",
                            f"Ø{d.pin_dia:g} × {d.pin_length:g}", len(pins), "pc",
                            notes=f"Glued into the box lid, {d.pin_length - d.pin_hole_depth:g} mm proud"))
    if recesses:
        pw, ph, _ = PLATE
        plates_a = [panel_prisms(rect_loop(yc - pw / 2, zc - ph / 2, yc + pw / 2, zc + ph / 2), LA - 2.5, LA - 0.1,
                                 frame_yz((0.0, 0.0, 0.0)))[0] for yc, zc in recesses]
        plates_b = [panel_prisms(rect_loop(yc - pw / 2, zc - ph / 2, yc + pw / 2, zc + ph / 2), 0.1, 2.5,
                                 frame_yz((LA, 0.0, 0.0)))[0] for yc, zc in recesses]
        trims.append(SolidPart("HP-A", "Hook plates (A halves)", "steel", plates_a, exA, "A"))
        trims.append(SolidPart("HP-B", "Hook plates (B halves)", "steel", plates_b, exB, "B"))
        hardware.append(BomItem("H2", "Interlocking hook plate (flush-mount panel connector), pair", "Hardware", "Steel",
                                f"{pw:g} × {ph:g} mm", len(recesses), "pair",
                                notes="Recessed 2.5 mm. Fit A's halves 2 mm higher so A rests on its feet"))
        hardware.append(BomItem("H3", "Countersunk screw for hook plates", "Hardware", "Zinc steel", "3.5 × 12",
                                8 * len(recesses), "pc", notes="4 per plate half"))
    if p.foot_pads:
        pr, pt_ = PAD
        for blk, x0, L, ex in (("A", 0.0, LA, exA), ("B", LA, LB, exB)):
            pads = [panel_prisms(circle_loop(x, y, pr / 2), -pt_, 0.0, frame_xy((x0, 0.0, 0.0)))[0]
                    for x in (40.0, L - 40.0) for y in (t / 2, W - t / 2)]
            trims.append(SolidPart(f"F-{blk}", f"Foot pads {blk}", "pad", pads, (ex[0], ex[1], ex[2] - 60), blk))
        hardware.append(BomItem("H4", "Anti-slip foot pad, self-adhesive rubber", "Hardware", "Rubber",
                                f"Ø{pr:g} × {pt_:g}", 8, "pc", notes="4 under the front wedge, 4 under the box"))

    pieces = [ln for info in (ia, ic) for ln in info.get("strips", [])]
    tread_total = sum(pieces) / 1000
    if p.tread == "rubber strips" and pieces:
        hardware.append(BomItem("T1", "Anti-slip rubber strip (glue into grooves)", "Linear", "Rubber",
                                f"{p.tread_width:g} × {p.tread_depth:g}", len(pieces), "pc", length=round(pieces[0], 1),
                                total=f"{tread_total:.2f} m", notes="Contact adhesive; ends run into the side housings"))
    elif p.tread == "wooden cleats" and pieces:
        hardware.append(BomItem("T1", "Wooden cleat (glued on)", "Linear", p.species,
                                f"{p.tread_width:g} × {p.tread_depth:g}", len(pieces), "pc", length=round(pieces[0], 1),
                                total=f"{tread_total:.2f} m", notes="Round over the top edges"))

    blocks = [Block("A", "Front wedge", "wedge", (0.0, 0.0), LA, h1, d.front, exA),
              Block("B", "Rear box", "box", (LA, 0.0), LB, h1, None, exB),
              Block("C", "Top wedge", "wedge", (LA, h1), LB, h2, d.top, exC)]
    panels = pa + pb + pc
    density = {"wood": d.density, "rubber": 1.3, "dowel": 0.72, "steel": 7.85, "pad": 1.1}
    for b in blocks:
        vol = sum(pn.solid.volume * density["wood"] for pn in panels if pn.solid.block == b.code)
        vol += sum(tr.volume * density[tr.material] for tr in trims if tr.block == b.code)
        b.weight_kg = vol / 1e6

    design = Design(p, d, blocks, panels, trims, hardware, len(pieces), tread_total)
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
