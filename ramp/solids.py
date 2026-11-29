"""Lightweight solid model: every part is one or more prisms.

A prism is a 2D region in the XZ plane (outer loop + hole loops, exact arcs as
DXF-style bulges) extruded along Y from y0 to y1. That is all this ramp needs,
and it keeps the deployment small (no OpenCascade).

Loop convention: outer loops counter-clockwise, hole loops clockwise in (x, z),
so the material is always on the left of the direction of travel.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import Polygon
from shapely.ops import unary_union

from .geometry import BPt, Design, Pt, area, bulge_arc, bulge_points, ccw

COLORS = {
    "ply": (0.85, 0.66, 0.42),
    "carpet": (0.20, 0.21, 0.23),
    "cleat": (0.93, 0.84, 0.66),
}


# ----------------------------------------------------------------------------
# loops
# ----------------------------------------------------------------------------

def reverse_loop(loop: list[BPt]) -> list[BPt]:
    """Same closed curve, opposite direction (bulges move to the other end and flip sign)."""
    k = len(loop)
    pts = [(x, y) for x, y, _ in loop]
    bul = [b for _, _, b in loop]
    out = []
    for j in range(k):
        i = (k - j) % k                 # new point j = old point i, going backwards
        prev = (i - 1) % k              # old segment prev -> i becomes new segment i -> prev
        out.append((pts[i][0], pts[i][1], -bul[prev]))
    return out


def loop_area(loop: list[BPt]) -> float:
    return area(bulge_points(loop, 32))


def orient(loop: list[BPt], ccw_wanted: bool) -> list[BPt]:
    return loop if (loop_area(loop) > 0) == ccw_wanted else reverse_loop(loop)


def circle_loop(cx: float, cz: float, r: float) -> list[BPt]:
    return [(cx - r, cz, 1.0), (cx + r, cz, 1.0)]


def poly_loop(pts: list[Pt]) -> list[BPt]:
    return [(x, z, 0.0) for x, z in pts]


def _clean(loop: list[BPt], tol: float = 1e-6) -> list[BPt]:
    out: list[BPt] = []
    for p in loop:
        if out and abs(p[0] - out[-1][0]) < tol and abs(p[1] - out[-1][1]) < tol:
            continue
        out.append(p)
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) < tol and abs(out[0][1] - out[-1][1]) < tol:
        out.pop()
    return out


# ----------------------------------------------------------------------------
# prisms & parts
# ----------------------------------------------------------------------------

@dataclass
class Prism:
    outer: list[BPt]                # CCW
    holes: list[list[BPt]]          # CW
    y0: float
    y1: float

    @property
    def volume(self) -> float:
        a = loop_area(self.outer) + sum(loop_area(h) for h in self.holes)  # holes are negative
        return a * (self.y1 - self.y0)


@dataclass
class SolidPart:
    code: str
    name: str
    material: str                   # ply / carpet / cleat
    prisms: list[Prism]
    explode: tuple[float, float, float] = (0, 0, 0)
    _mesh: dict = field(default_factory=dict, repr=False)

    @property
    def volume(self) -> float:
        return sum(p.volume for p in self.prisms)

    def mesh(self, coarse: bool = False) -> tuple[np.ndarray, np.ndarray]:
        """Triangle mesh. coarse=True: rougher arcs and no small holes (for hidden-line depth buffers)."""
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


def make_prism(outer: list[BPt], holes: list[list[BPt]], y0: float, y1: float) -> Prism:
    return Prism(orient(_clean(outer), True), [orient(_clean(h), False) for h in holes], min(y0, y1), max(y0, y1))


def _shapely_regions(profile: list[Pt], pockets: list[list[Pt]]) -> list[tuple[list[Pt], list[list[Pt]]]]:
    """profile minus pockets (straight-edged), as (outer, holes) point lists."""
    poly = Polygon(profile)
    if pockets:
        poly = poly.difference(unary_union([Polygon(pk).buffer(0) for pk in pockets]))
    geoms = [poly] if poly.geom_type == "Polygon" else list(getattr(poly, "geoms", []))
    out = []
    for g in geoms:
        if g.is_empty or g.area < 1.0:
            continue
        g = g.simplify(1e-6)
        out.append((list(g.exterior.coords)[:-1], [list(i.coords)[:-1] for i in g.interiors]))
    return out


def build_solids(design: Design) -> list[SolidPart]:
    p = design.params
    parts: list[SolidPart] = []

    for sd in design.sides:
        hole_loops = [circle_loop(hx, hz, p.screw_hole_dia / 2) for hx, hz in sd.holes]
        win = [sd.window] if sd.window else []
        d = p.dado_depth if sd.pockets else 0.0
        # the layer that carries the pockets is next to the inner face
        if abs(sd.inner_y - sd.y1) < 1e-9:      # right side: inner face at y1
            outer_y, inner_y = (sd.y0, sd.y1 - d), (sd.y1 - d, sd.y1)
        else:                                   # left side: inner face at y0
            outer_y, inner_y = (sd.y0 + d, sd.y1), (sd.y0, sd.y0 + d)
        prisms = [make_prism(poly_loop(sd.profile), win + hole_loops, *outer_y)]
        if d > 0:
            for outer, holes in _shapely_regions(sd.profile, sd.pockets):
                op = Polygon(outer)
                extra = [w for w in win if op.contains(Polygon(bulge_points(w)))]
                prisms.append(make_prism(poly_loop(outer), [poly_loop(h) for h in holes] + extra, *inner_y))
        parts.append(SolidPart(sd.code, sd.name, "ply", prisms, sd.explode))

    for s in design.slabs:
        parts.append(SolidPart(s.code, s.name, "ply", [make_prism(poly_loop(s.section), [], s.y0, s.y1)], s.explode))

    ci = cp = 0
    for tr in design.trims:
        if tr.kind == "cleat":
            ci += 1
            code, name = f"C1-{ci}", f"Cleat {ci}"
        else:
            cp += 1
            code, name = f"CP-{cp}", "Carpet (deck)" if cp == 1 else "Carpet (landing)"
        parts.append(SolidPart(code, name, tr.kind, [make_prism(poly_loop(tr.section), [], tr.y0, tr.y1)], tr.explode))
    return parts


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
    """(cx, cz, r, start_angle, sweep) of segment i, or None for a straight segment."""
    if abs(loop[i][2]) < 1e-12:
        return None
    return bulge_arc(loop[i], loop[(i + 1) % len(loop)])


__all__ = ["COLORS", "Prism", "SolidPart", "build_solids", "ccw", "arc_of", "is_corner", "segment_tangents"]
