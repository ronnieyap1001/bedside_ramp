"""Pure 2D geometry of the ramp: the single source of truth.

Assembly coordinate system (mm):
    X  along the ramp, 0 = floor tip, +X towards the bed
    Y  across the ramp, 0 = right-hand outer face (standing at the floor end, facing the bed)
    Z  up, 0 = floor

Side panels are profiles in the XZ plane, extruded in Y.
Cross panels (deck, landing, back, base) are 4-point sections in XZ, extruded in Y
between the side panels and into their dado pockets.

Everything else (3D solids, drawings, CNC files, BOM) is generated from the
`Design` object returned by `build_design`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .params import DADO_END_GAP, Derived, RampParams, derive

Pt = tuple[float, float]
BPt = tuple[float, float, float]  # x, y, bulge (DXF convention, for the segment to the next point)


# ----------------------------------------------------------------------------
# Small polygon toolkit (convex polygons, CCW)
# ----------------------------------------------------------------------------

def area(poly: list[Pt]) -> float:
    s = 0.0
    for i, (x0, y0) in enumerate(poly):
        x1, y1 = poly[(i + 1) % len(poly)]
        s += x0 * y1 - x1 * y0
    return s / 2


def ccw(poly: list[Pt]) -> list[Pt]:
    return poly if area(poly) >= 0 else list(reversed(poly))


def bbox(points) -> tuple[float, float, float, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _clip_halfplane(poly: list[Pt], n: Pt, c: float) -> list[Pt]:
    """Keep the part of `poly` where n·p <= c (Sutherland-Hodgman, one edge)."""
    out: list[Pt] = []
    if not poly:
        return out
    k = len(poly)
    for i in range(k):
        p, q = poly[i], poly[(i + 1) % k]
        dp = n[0] * p[0] + n[1] * p[1] - c
        dq = n[0] * q[0] + n[1] * q[1] - c
        if dp <= 1e-9:
            out.append(p)
        if (dp < -1e-9 and dq > 1e-9) or (dp > 1e-9 and dq < -1e-9):
            f = dp / (dp - dq)
            out.append((p[0] + f * (q[0] - p[0]), p[1] + f * (q[1] - p[1])))
    return _dedupe(out)


def _dedupe(poly: list[Pt], tol: float = 1e-6) -> list[Pt]:
    res: list[Pt] = []
    for p in poly:
        if not res or abs(p[0] - res[-1][0]) > tol or abs(p[1] - res[-1][1]) > tol:
            res.append(p)
    if len(res) > 1 and abs(res[0][0] - res[-1][0]) <= tol and abs(res[0][1] - res[-1][1]) <= tol:
        res.pop()
    return res


def halfplanes(poly: list[Pt]) -> list[tuple[Pt, float]]:
    """Outward half-planes (n, c) of a convex CCW polygon: inside is n·p <= c."""
    poly = ccw(poly)
    hp = []
    for i, p in enumerate(poly):
        q = poly[(i + 1) % len(poly)]
        dx, dy = q[0] - p[0], q[1] - p[1]
        ln = math.hypot(dx, dy)
        if ln < 1e-9:
            continue
        n = (dy / ln, -dx / ln)
        hp.append((n, n[0] * p[0] + n[1] * p[1]))
    return hp


def clip_convex(subject: list[Pt], clip: list[Pt]) -> list[Pt]:
    out = list(subject)
    for n, c in halfplanes(clip):
        out = _clip_halfplane(out, n, c)
        if not out:
            break
    return out


def offset_convex(poly: list[Pt], d: float) -> list[Pt]:
    """Offset a convex polygon by d (negative = inwards) with sharp corners.
    Inward offsets that make edges vanish are handled correctly."""
    hp = halfplanes(poly)
    x0, y0, x1, y1 = bbox(poly)
    big = max(x1 - x0, y1 - y0) + abs(d) * 4 + 10
    out = [(x0 - big, y0 - big), (x1 + big, y0 - big), (x1 + big, y1 + big), (x0 - big, y1 + big)]
    for n, c in hp:
        out = _clip_halfplane(out, n, c + d)
        if not out:
            return []
    return out if len(out) >= 3 and abs(area(out)) > 1e-6 else []


def round_offset(poly: list[Pt], r: float) -> list[BPt]:
    """Outward offset of a convex CCW polygon by r with round corners, as a bulge polyline."""
    poly = ccw(poly)
    if r <= 1e-9:
        return [(x, y, 0.0) for x, y in poly]
    k = len(poly)
    normals = []
    for i in range(k):
        p, q = poly[i], poly[(i + 1) % k]
        dx, dy = q[0] - p[0], q[1] - p[1]
        ln = math.hypot(dx, dy)
        normals.append((dy / ln, -dx / ln))
    out: list[BPt] = []
    for i in range(k):
        n_in = normals[i - 1]
        n_out = normals[i]
        v = poly[i]
        a = (v[0] + r * n_in[0], v[1] + r * n_in[1])
        b = (v[0] + r * n_out[0], v[1] + r * n_out[1])
        sweep = math.atan2(n_in[0] * n_out[1] - n_in[1] * n_out[0], n_in[0] * n_out[0] + n_in[1] * n_out[1])
        if abs(sweep) < 1e-6:
            out.append((a[0], a[1], 0.0))
        else:
            out.append((a[0], a[1], math.tan(sweep / 4)))
            out.append((b[0], b[1], 0.0))
    return out


def bulge_points(poly: list[BPt], seg_per_rad: float = 8) -> list[Pt]:
    """Discretise a closed bulge polyline into points (for previews / drawings)."""
    pts: list[Pt] = []
    k = len(poly)
    for i in range(k):
        x0, y0, b = poly[i]
        x1, y1, _ = poly[(i + 1) % k]
        pts.append((x0, y0))
        if abs(b) > 1e-9:
            cx, cy, rad, a0, theta = bulge_arc(poly[i], poly[(i + 1) % k])
            n = max(2, int(abs(theta) * seg_per_rad))
            for j in range(1, n):
                a = a0 + theta * j / n
                pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    return pts


def bulge_arc(p0: BPt, p1) -> tuple[float, float, float, float, float]:
    """Arc of a bulge segment: centre x, centre y, radius, start angle, signed sweep (rad)."""
    x0, y0, b = p0
    x1, y1 = p1[0], p1[1]
    theta = 4 * math.atan(b)
    chord = math.hypot(x1 - x0, y1 - y0)
    r = chord / (2 * math.sin(theta / 2))          # signed like the bulge
    h = r * math.cos(theta / 2)
    ux, uy = (x1 - x0) / chord, (y1 - y0) / chord
    cx, cy = (x0 + x1) / 2 - uy * h, (y0 + y1) / 2 + ux * h  # left of chord for positive bulge
    return cx, cy, abs(r), math.atan2(y0 - cy, x0 - cx), theta


def bulge_arc_mid(p0: BPt, p1: BPt) -> Pt:
    """Mid point of the arc from p0 to p1 (bulge of p0)."""
    x0, y0, b = p0
    x1, y1 = p1[0], p1[1]
    mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    chord = math.hypot(x1 - x0, y1 - y0)
    sagitta = b * chord / 2
    ux, uy = (x1 - x0) / chord, (y1 - y0) / chord
    # positive bulge = CCW arc = arc lies to the right of the chord direction
    return mx + uy * sagitta, my - ux * sagitta


# ----------------------------------------------------------------------------
# Design data
# ----------------------------------------------------------------------------

@dataclass
class Slab:
    """A cross panel: 4-point section in XZ, extruded between y0 and y1."""
    code: str
    name: str
    section: list[Pt]           # CCW, assembly XZ
    y0: float
    y1: float
    length: float               # cut length (long edge of section)
    centerline: tuple[Pt, Pt]   # mid-thickness line in XZ, used for screw positions
    explode: tuple[float, float, float] = (0, 0, 0)


@dataclass
class Side:
    code: str
    name: str
    hand: str                   # "left" / "right"
    y0: float
    y1: float
    inner_y: float              # y of the face that carries the pockets
    profile: list[Pt]           # CCW, assembly XZ
    pockets: list[list[Pt]]     # XZ
    window: list[BPt] | None    # XZ bulge polyline
    holes: list[Pt]             # XZ
    explode: tuple[float, float, float] = (0, 0, 0)


@dataclass
class Trim:
    """Non-CNC items shown in 3D: carpet and cleats."""
    kind: str                   # "carpet" / "cleat"
    section: list[Pt]
    y0: float
    y1: float
    explode: tuple[float, float, float] = (0, 0, 0)


@dataclass
class FlatPart:
    """A part as the CNC sees it: flat, pocket face up, origin at its lower-left corner."""
    code: str
    name: str
    qty: int
    thickness: float
    material: str
    outline: list[Pt]
    cutouts: list[list[BPt]] = field(default_factory=list)
    pockets: list[list[Pt]] = field(default_factory=list)
    pocket_depth: float = 0.0
    holes: list[tuple[float, float, float]] = field(default_factory=list)  # x, y, dia
    notes: str = ""

    @property
    def size(self) -> tuple[float, float]:
        x0, y0, x1, y1 = bbox(self.outline)
        return x1 - x0, y1 - y0

    @property
    def area_m2(self) -> float:
        a = abs(area(self.outline))
        for c in self.cutouts:
            a -= abs(area(bulge_points(c)))
        return a / 1e6


@dataclass
class Design:
    params: RampParams
    derived: Derived
    sides: list[Side]
    slabs: list[Slab]
    trims: list[Trim]
    flats: list[FlatPart]
    cleat_count: int
    cleat_length: float
    carpet_length: float
    carpet_width: float
    screw_count: int

    @property
    def warnings(self) -> list[str]:
        return self.derived.warnings

    @property
    def errors(self) -> list[str]:
        return self.derived.errors


# ----------------------------------------------------------------------------
# Builder
# ----------------------------------------------------------------------------

def _hole_positions(a: Pt, b: Pt, spacing: float, margin: float = 40) -> list[Pt]:
    ln = math.hypot(b[0] - a[0], b[1] - a[1])
    if ln <= 0:
        return []
    m = min(margin, ln / 4)
    usable = ln - 2 * m
    n = max(2, math.ceil(usable / spacing) + 1) if usable > 20 else 1
    pts = []
    for i in range(n):
        f = 0.5 if n == 1 else (m + usable * i / (n - 1)) / ln
        pts.append((a[0] + f * (b[0] - a[0]), a[1] + f * (b[1] - a[1])))
    return pts


def build_design(p: RampParams) -> Design:
    d = derive(p)
    if d.errors:
        raise DesignError(d.errors)

    L, H, W, t = p.length, p.height, p.width, p.thickness
    lip = p.side_lip
    A = d.angle_rad
    cA, sA, tA = math.cos(A), math.sin(A), math.tan(A)
    n = (sA, -cA)  # unit normal pointing down/into the deck from its top face

    xo = d.tip_offset

    def T(s):  # deck top line (meets the virtual floor at x = -xo)
        return (s * cA - xo, s * sA)

    def B(s):  # deck bottom line
        x, z = T(s)
        return (x + t * n[0], z + t * n[1])

    lo, hi = d.deck_low_s, d.deck_high_s
    run = d.run
    x_lf = run + t * sA                     # landing front edge
    zb = t if p.include_base else 0.0       # top of base / bottom of back panel
    x_b0 = (t + t / cA) / tA - xo + 1.0     # base front edge (1 mm clear of deck)

    ins = max(p.dado_depth - DADO_END_GAP, 0)
    y_in0, y_in1 = t - ins, W - t + ins     # cross panels' Y extent

    # ---- cross panels ---------------------------------------------------
    slabs: list[Slab] = []
    deck_sec = ccw([T(lo), B(lo), B(hi), T(hi)])
    deck_cl = ((T(lo)[0] + t / 2 * n[0], T(lo)[1] + t / 2 * n[1]),
               (T(hi)[0] + t / 2 * n[0], T(hi)[1] + t / 2 * n[1]))
    slabs.append(Slab("P2", "Deck", deck_sec, y_in0, y_in1, d.deck_length, deck_cl, (0, 0, 180)))

    land_sec = ccw([(x_lf, H - t), (L, H - t), (L, H), (x_lf, H)])
    slabs.append(Slab("P3", "Landing", land_sec, y_in0, y_in1, L - x_lf,
                      ((x_lf, H - t / 2), (L, H - t / 2)), (60, 0, 260)))

    back_sec = ccw([(L - t, zb), (L, zb), (L, H - t), (L - t, H - t)])
    slabs.append(Slab("P4", "Back panel", back_sec, y_in0, y_in1, H - t - zb,
                      ((L - t / 2, zb), (L - t / 2, H - t)), (220, 0, 0)))

    if p.include_base:
        base_sec = ccw([(x_b0, 0), (L - t, 0), (L - t, t), (x_b0, t)])
        slabs.append(Slab("P5", "Cubby floor", base_sec, y_in0, y_in1, L - t - x_b0,
                          ((x_b0, t / 2), (L - t, t / 2)), (0, 0, -140)))

    # ---- side panels ----------------------------------------------------
    blo = B(lo)
    F = (blo[0] - (t + lip) * sA, blo[1] + (t + lip) * cA)
    x_c = (H + lip - lip / cA) / tA - xo
    profile = ccw([blo, (L, 0), (L, H + lip), (x_c, H + lip), F])

    pockets: list[list[Pt]] = []
    if p.dado_depth > 0:
        for s in slabs:
            grown = offset_convex(s.section, p.dado_clearance / 2)
            clipped = clip_convex(grown, profile)
            if len(clipped) >= 3:
                pockets.append(clipped)

    holes: list[Pt] = []
    for s in slabs:
        holes += _hole_positions(*s.centerline, p.screw_spacing)

    # cubby window (convex region under the deck, above base, in front of back panel)
    cubby_box = [(-10 * L, -10 * H), (10 * L, -10 * H), (10 * L, 10 * H), (-10 * L, 10 * H)]
    cubby = cubby_box
    for nn, c in [((0, -1), -zb), ((1, 0), L - t), ((0, 1), H - t), ((-sA, cA), -t + sA * xo)]:
        # last half-plane: under the deck bottom  <=>  -sinA*(x+xo) + cosA*z <= -t
        cubby = _clip_halfplane(cubby, nn, c)
    window: list[BPt] | None = None
    if p.window != "none":
        core = offset_convex(cubby, -(p.window_margin + p.window_radius))
        if core and min(bbox(core)[2] - bbox(core)[0], bbox(core)[3] - bbox(core)[1]) > 10:
            window = round_offset(core, p.window_radius)
        else:
            d.warnings.append("Ramp is too small for the side window with this border; window omitted.")

    sides = []
    # right side: y in [0, t]; left side: y in [W - t, W]
    for hand, code, y0, y1, inner, ex in [("right", "P1-R", 0, t, t, (0, -160, 0)),
                                          ("left", "P1-L", W - t, W, W - t, (0, 160, 0))]:
        has_win = window is not None and p.window in ("both", hand)
        sides.append(Side(code, f"Side panel ({hand})", hand, y0, y1, inner, profile, pockets,
                          window if has_win else None, holes, ex))

    # ---- carpet & cleats (3D + BOM only) ---------------------------------
    ct = p.carpet_thickness
    up = (-n[0], -n[1])
    trims: list[Trim] = []
    tlo, thi = T(lo), T(hi)
    trims.append(Trim("carpet", ccw([tlo, thi, (thi[0] + ct * up[0], thi[1] + ct * up[1]),
                                     (tlo[0] + ct * up[0], tlo[1] + ct * up[1])]), t, W - t, (0, 0, 300)))
    trims.append(Trim("carpet", ccw([(run, H), (L, H), (L, H + ct), (run, H + ct)]), t, W - t, (60, 0, 380)))

    e = min(p.cleat_spacing * 0.5, 75)
    avail = d.deck_length - 2 * e
    n_cleats = max(1, int(avail // p.cleat_spacing) + 1) if avail > 0 else 1
    start = lo + (d.deck_length - (n_cleats - 1) * p.cleat_spacing) / 2
    cleat_len = d.inner_width - 4
    for i in range(n_cleats):
        s = start + i * p.cleat_spacing
        a0 = T(s - p.cleat_width / 2)
        a1 = T(s + p.cleat_width / 2)
        b0 = (a0[0] + ct * up[0], a0[1] + ct * up[1])
        b1 = (a1[0] + ct * up[0], a1[1] + ct * up[1])
        c0 = (b0[0] + p.cleat_height * up[0], b0[1] + p.cleat_height * up[1])
        c1 = (b1[0] + p.cleat_height * up[0], b1[1] + p.cleat_height * up[1])
        trims.append(Trim("cleat", ccw([b0, b1, c1, c0]), t + 2, W - t - 2, (0, 0, 420)))

    carpet_len = d.deck_length + (L - run) + t + p.carpet_allowance  # deck + landing + wrap over nose
    carpet_w = d.inner_width

    # ---- flat parts (CNC view) ---------------------------------------
    flats: list[FlatPart] = []
    x0, z0, x1, z1 = bbox(profile)
    for sd in sides:
        mirror = sd.hand == "right"  # right side's inner face looks along -X when viewed from inside

        def m(pt, _mirror=mirror):
            return ((x1 - pt[0]) if _mirror else (pt[0] - x0), pt[1] - z0)

        outline = ccw([m(q) for q in profile])
        cut = []
        if sd.window:
            w = [(*m((q[0], q[1])), -q[2] if mirror else q[2]) for q in sd.window]
            cut.append(w)
        flats.append(FlatPart(
            code=sd.code, name=sd.name, qty=1, thickness=t, material=p.material,
            outline=outline, cutouts=cut,
            pockets=[ccw([m(q) for q in pk]) for pk in sd.pockets],
            pocket_depth=p.dado_depth,
            holes=[(*m(h), p.screw_hole_dia) for h in sd.holes],
            notes="Pockets on inner face. Countersink pilot holes from outer face.",
        ))
    for s in slabs:
        flats.append(FlatPart(
            code=s.code, name=s.name, qty=1, thickness=t, material=p.material,
            outline=[(0, 0), (s.length, 0), (s.length, s.y1 - s.y0), (0, s.y1 - s.y0)],
            notes="Square edges. Sits in side panel dados." if p.dado_depth > 0 else "Square edges. Butt joint.",
        ))

    screws = 2 * len(holes)
    return Design(p, d, sides, slabs, trims, flats, n_cleats, cleat_len, carpet_len, carpet_w, screws)


class DesignError(ValueError):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors
