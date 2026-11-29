"""Pure 2D helpers shared by the product geometry and the solid engine.

Closed loops are lists of points. A "bulge loop" (BPt) carries a DXF-style bulge on
each point for the segment to the next point: bulge = tan(sweep / 4), positive =
counter-clockwise arc, 0 = straight line. Full circles are two points with bulge 1.
"""
from __future__ import annotations

import math

Pt = tuple[float, float]
BPt = tuple[float, float, float]  # x, y, bulge (for the segment to the next point)


# ----------------------------------------------------------------------------
# polygons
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


def clip_halfplane(poly: list[Pt], n: Pt, c: float) -> list[Pt]:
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
    return dedupe(out)


_clip_halfplane = clip_halfplane  # backwards-compatible name


def dedupe(poly: list[Pt], tol: float = 1e-6) -> list[Pt]:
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
        out = clip_halfplane(out, n, c)
        if not out:
            break
    return out


def region(halfplane_list: list[tuple[Pt, float]], size: float = 1e5) -> list[Pt]:
    """Convex polygon = intersection of half-planes n·p <= c (CCW)."""
    poly = [(-size, -size), (size, -size), (size, size), (-size, size)]
    for n, c in halfplane_list:
        poly = clip_halfplane(poly, n, c)
        if not poly:
            return []
    return ccw(poly)


def offset_convex(poly: list[Pt], d: float) -> list[Pt]:
    """Offset a convex polygon by d (negative = inwards) with sharp corners.
    Inward offsets that make edges vanish are handled correctly."""
    hp = halfplanes(poly)
    x0, y0, x1, y1 = bbox(poly)
    big = max(x1 - x0, y1 - y0) + abs(d) * 4 + 10
    out = [(x0 - big, y0 - big), (x1 + big, y0 - big), (x1 + big, y1 + big), (x0 - big, y1 + big)]
    for n, c in hp:
        out = clip_halfplane(out, n, c + d)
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


def rounded_inset(poly: list[Pt], margin: float, radius: float, min_size: float = 10.0) -> list[BPt] | None:
    """Convex region shrunk by `margin` with corners rounded to `radius` (None if too small)."""
    core = offset_convex(poly, -(margin + radius))
    if not core:
        return None
    x0, y0, x1, y1 = bbox(core)
    if min(x1 - x0, y1 - y0) <= min_size:
        return None
    return round_offset(core, radius)


# ----------------------------------------------------------------------------
# bulge arcs
# ----------------------------------------------------------------------------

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


def bulge_points(poly: list[BPt], seg_per_rad: float = 8) -> list[Pt]:
    """Discretise a closed bulge polyline into points (for previews / drawings)."""
    pts: list[Pt] = []
    k = len(poly)
    for i in range(k):
        x0, y0, b = poly[i]
        pts.append((x0, y0))
        if abs(b) > 1e-9:
            cx, cy, rad, a0, theta = bulge_arc(poly[i], poly[(i + 1) % k])
            n = max(2, int(abs(theta) * seg_per_rad))
            for j in range(1, n):
                a = a0 + theta * j / n
                pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    return pts


# ----------------------------------------------------------------------------
# loops
# ----------------------------------------------------------------------------

def reverse_loop(loop: list[BPt]) -> list[BPt]:
    """Same closed curve, opposite direction (bulges move to the other end and flip sign)."""
    k = len(loop)
    out = []
    for j in range(k):
        i = (k - j) % k                 # new point j = old point i, going backwards
        prev = (i - 1) % k              # old segment prev -> i becomes new segment i -> prev
        out.append((loop[i][0], loop[i][1], -loop[prev][2]))
    return out


def loop_area(loop: list[BPt]) -> float:
    return area(bulge_points(loop, 32))


def orient(loop: list[BPt], ccw_wanted: bool) -> list[BPt]:
    return loop if (loop_area(loop) > 0) == ccw_wanted else reverse_loop(loop)


def clean_loop(loop: list[BPt], tol: float = 1e-6) -> list[BPt]:
    out: list[BPt] = []
    for p in loop:
        if out and abs(p[0] - out[-1][0]) < tol and abs(p[1] - out[-1][1]) < tol:
            continue
        out.append(p)
    if len(out) > 1 and abs(out[0][0] - out[-1][0]) < tol and abs(out[0][1] - out[-1][1]) < tol:
        out.pop()
    return out


def poly_loop(pts: list[Pt]) -> list[BPt]:
    return [(x, y, 0.0) for x, y in pts]


def circle_loop(cx: float, cy: float, r: float) -> list[BPt]:
    return [(cx - r, cy, 1.0), (cx + r, cy, 1.0)]


def rect_loop(x0: float, y0: float, x1: float, y1: float, r: float = 0.0) -> list[BPt]:
    """Axis-aligned rectangle, optionally with rounded corners (CCW)."""
    if r <= 1e-9:
        return poly_loop([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
    return round_offset([(x0 + r, y0 + r), (x1 - r, y0 + r), (x1 - r, y1 - r), (x0 + r, y1 - r)], r)


def transform_loop(loop: list[BPt], fn, mirror: bool = False) -> list[BPt]:
    """Apply a point mapping; `mirror=True` if the mapping flips orientation (bulges change sign)."""
    return [(*fn((x, y)), -b if mirror else b) for x, y, b in loop]


def loop_bbox(loop: list[BPt]) -> tuple[float, float, float, float]:
    return bbox(bulge_points(loop, 16))
