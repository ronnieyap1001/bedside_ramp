"""Lightweight solid model: every part is one or more prisms.

A prism is a 2D region (outer loop + hole loops, exact arcs as DXF-style bulges)
in the (u, v) plane of a Frame, extruded along the frame normal N from w0 to w1.
Frames are right-handed: N = U x V. Ready-made frames:

    frame_xz()  U=X, V=Z, N=-Y  (side-plane parts; w = -y)
    frame_xy()  U=X, V=Y, N=+Z  (horizontal plates: lids, bases)
    frame_yz()  U=Y, V=Z, N=+X  (end panels: fronts, backs)

Loop convention: outer loops counter-clockwise, hole loops clockwise in (u, v),
so the material is always on the left of the direction of travel.

That is all flat-pack / sheet / extruded parts need, and it keeps the deployment
small (no OpenCascade).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

from .geom2d import (BPt, Pt, bulge_arc, bulge_points, circle_loop, clean_loop, loop_area, orient,
                     poly_loop, reverse_loop)

COLORS = {
    "wood": (0.80, 0.62, 0.40),
    "rubber": (0.17, 0.17, 0.18),
    "steel": (0.62, 0.64, 0.67),
    "dowel": (0.91, 0.80, 0.60),
    "pad": (0.10, 0.10, 0.10),
    "carpet": (0.24, 0.25, 0.28),
    "screw": (0.78, 0.79, 0.80),
    "bed": (0.70, 0.70, 0.70),
    # legacy materials (first ramp)
    "ply": (0.85, 0.66, 0.42),
    "cleat": (0.93, 0.84, 0.66),
}

__all__ = ["COLORS", "Frame", "Pocket", "Prism", "SolidPart", "arc_of", "frame_xy", "frame_xz", "frame_yz",
           "is_corner", "make_prism", "panel_prisms", "reverse_loop", "loop_area", "circle_loop", "poly_loop",
           "segment_tangents", "xz_prism"]


# ----------------------------------------------------------------------------
# frames
# ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Frame:
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0)
    U: tuple[float, float, float] = (1.0, 0.0, 0.0)
    V: tuple[float, float, float] = (0.0, 0.0, 1.0)

    @property
    def N(self) -> tuple[float, float, float]:
        return tuple(float(c) for c in np.cross(self.U, self.V))

    @property
    def matrix(self) -> np.ndarray:
        """3x3 with columns U, V, N (local -> world rotation, det +1)."""
        return np.column_stack([self.U, self.V, self.N])

    def to_world(self, uvw) -> np.ndarray:
        a = np.asarray(uvw, dtype=float)
        return np.asarray(self.origin) + a @ self.matrix.T

    def point(self, u: float, v: float, w: float) -> tuple[float, float, float]:
        return tuple(float(c) for c in self.to_world([u, v, w]))

    def vector(self, du: float, dv: float, dw: float = 0.0) -> tuple[float, float, float]:
        return tuple(float(c) for c in self.matrix @ np.array([du, dv, dw]))

    def key(self) -> tuple:
        return tuple(round(c, 6) for c in (*self.origin, *self.U, *self.V))


def frame_xz(origin=(0.0, 0.0, 0.0)) -> Frame:
    return Frame(tuple(origin), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))


def frame_xy(origin=(0.0, 0.0, 0.0)) -> Frame:
    return Frame(tuple(origin), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))


def frame_yz(origin=(0.0, 0.0, 0.0)) -> Frame:
    return Frame(tuple(origin), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


FRAME_XZ = frame_xz()


# ----------------------------------------------------------------------------
# prisms & parts
# ----------------------------------------------------------------------------

@dataclass
class Prism:
    outer: list[BPt]                # CCW in (u, v)
    holes: list[list[BPt]]          # CW in (u, v)
    w0: float
    w1: float
    frame: Frame = FRAME_XZ

    @property
    def volume(self) -> float:
        a = loop_area(self.outer) + sum(loop_area(h) for h in self.holes)  # holes are negative
        return a * (self.w1 - self.w0)


@dataclass
class SolidPart:
    code: str
    name: str
    material: str                   # key of COLORS
    prisms: list[Prism]
    explode: tuple[float, float, float] = (0, 0, 0)
    block: str = ""
    color: tuple[float, float, float] | None = None     # overrides the material colour (sample bed)
    _mesh: dict = field(default_factory=dict, repr=False)

    @property
    def volume(self) -> float:
        return sum(p.volume for p in self.prisms)

    def mesh(self, coarse: bool = False) -> tuple[np.ndarray, np.ndarray]:
        """Triangle mesh in world mm. coarse=True: rougher arcs and no small holes (hidden-line depth buffers)."""
        if coarse not in self._mesh:
            from .mesh import prism_mesh
            vs, ts, off = [], [], 0
            for pr in self.prisms:
                v, t = prism_mesh(pr, tol=0.6, min_hole_area=200.0) if coarse else prism_mesh(pr)
                vs.append(v)
                ts.append(t + off)
                off += len(v)
            self._mesh[coarse] = (np.vstack(vs), np.vstack(ts))
        return self._mesh[coarse]


def make_prism(outer: list[BPt], holes: list[list[BPt]], w0: float, w1: float, frame: Frame = FRAME_XZ) -> Prism:
    return Prism(orient(clean_loop(outer), True), [orient(clean_loop(h), False) for h in holes],
                 min(w0, w1), max(w0, w1), frame)


def xz_prism(outer: list[BPt], holes: list[list[BPt]], y0: float, y1: float, origin=(0.0, 0.0, 0.0)) -> Prism:
    """Region in the XZ plane extruded along +Y from y0 to y1 (w = -y in frame_xz)."""
    return make_prism(outer, holes, -y1, -y0, frame_xz(origin))


# ----------------------------------------------------------------------------
# panels with through-cuts and pockets -> stacked layer prisms
# ----------------------------------------------------------------------------

@dataclass
class Pocket:
    loop: list[BPt]                 # in the panel's (u, v)
    depth: float
    face: str = "top"               # "top" = the w1 face, "bottom" = the w0 face


def _poly(loop: list[BPt], seg_per_rad: float = 24) -> Polygon:
    return Polygon(bulge_points(loop, seg_per_rad)).buffer(0)


def _regions(outline: list[BPt], subtract: list[list[BPt]]) -> list[tuple[list[BPt], list[list[BPt]]]]:
    """outline minus `subtract` loops as (outer, holes) bulge loops.
    Features strictly inside the material and not touching each other stay exact (arcs kept);
    the rest is subtracted with shapely (straight segments)."""
    outer_poly = _poly(outline)
    polys = [_poly(s) for s in subtract]
    shrunk = outer_poly.buffer(-0.01)
    exact, linear = [], []
    for i, (s, p) in enumerate(zip(subtract, polys)):
        alone = not any(i != j and p.buffer(0.01).intersects(q) for j, q in enumerate(polys))
        (exact if shrunk.contains(p) and alone else linear).append((s, p))
    if not linear:
        return [(outline, [s for s, _ in exact])]
    base = outer_poly.difference(unary_union([p for _, p in linear]))
    geoms = [base] if base.geom_type == "Polygon" else list(getattr(base, "geoms", []))
    out = []
    for g in geoms:
        if g.is_empty or g.area < 1.0:
            continue
        g = g.simplify(1e-6)
        holes = [poly_loop(list(r.coords)[:-1]) for r in g.interiors]
        gs = g.buffer(-0.005)
        holes += [s for s, p in exact if gs.contains(p)]
        out.append((poly_loop(list(g.exterior.coords)[:-1]), holes))
    return out


def panel_prisms(outline: list[BPt], w0: float, w1: float, frame: Frame,
                 cutouts: list[list[BPt]] = (), pockets: list[Pocket] = ()) -> list[Prism]:
    """Solid panel: outline minus through-cutouts, with pockets of any depth on either face,
    as a stack of layer prisms (one layer between each pair of distinct depths)."""
    levels = {round(w0, 9), round(w1, 9)}
    for pk in pockets:
        lv = w1 - pk.depth if pk.face == "top" else w0 + pk.depth
        if w0 + 1e-6 < lv < w1 - 1e-6:
            levels.add(round(lv, 9))
    levels = sorted(levels)
    prisms: list[Prism] = []
    for a, b in zip(levels[:-1], levels[1:]):
        removed = [pk.loop for pk in pockets
                   if (pk.face == "top" and w1 - pk.depth <= a + 1e-6) or (pk.face != "top" and w0 + pk.depth >= b - 1e-6)]
        for o, hs in _regions(outline, list(cutouts) + removed):
            prisms.append(make_prism(o, hs, a, b, frame))
    return prisms


def build_solids(design) -> list[SolidPart]:
    """All solids of a design (panels + trims), in a stable order."""
    return design.solids


# ----------------------------------------------------------------------------
# helpers shared by writers
# ----------------------------------------------------------------------------

def segment_tangents(loop: list[BPt], i: int) -> tuple[tuple[float, float], tuple[float, float]]:
    """Unit tangent at the start and end of segment i (in loop direction)."""
    x0, z0, b = loop[i]
    x1, z1, _ = loop[(i + 1) % len(loop)]
    ln = math.hypot(x1 - x0, z1 - z0)
    ux, uz = (x1 - x0) / ln, (z1 - z0) / ln
    if abs(b) < 1e-12:
        return (ux, uz), (ux, uz)
    half = 2 * math.atan(b)  # half the sweep

    def rot(a):
        return (ux * math.cos(a) - uz * math.sin(a), ux * math.sin(a) + uz * math.cos(a))
    return rot(-half), rot(half)


def is_corner(loop: list[BPt], i: int, deg: float = 1.0) -> bool:
    """True if the loop turns sharply at vertex i (not a smooth line/arc tangency)."""
    _, t_in = segment_tangents(loop, (i - 1) % len(loop))
    t_out, _ = segment_tangents(loop, i)
    c = max(-1.0, min(1.0, t_in[0] * t_out[0] + t_in[1] * t_out[1]))
    return math.degrees(math.acos(c)) > deg


def arc_of(loop: list[BPt], i: int):
    """(cu, cv, r, start_angle, sweep) of segment i, or None for a straight segment."""
    if abs(loop[i][2]) < 1e-12:
        return None
    return bulge_arc(loop[i], loop[(i + 1) % len(loop)])


Pt = Pt  # re-export for type hints
