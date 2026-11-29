"""Hidden-line projection for drawings, without a CAD kernel.

1. Rasterise every triangle of the model into a depth buffer for the view.
2. Walk along every real model edge (cap outlines + wall edges at loop
   vertices), sampling densely, and mark each sample visible or hidden by
   comparing its depth with the buffer.
3. Return visible / hidden 2D polylines in view coordinates (mm).

View coordinates: u = P·right, v = P·up, with right = view_dir × up and
up_ortho = right × view_dir (same convention as before, so front view gives
u = X, v = Z; top view u = X, v = Y; right view u = Y, v = Z).
"""
from __future__ import annotations

import numpy as np
import shapely
from shapely.geometry import LineString
from shapely.ops import unary_union

from .mesh import loop_points
from .solids import SolidPart


def view_basis(view_dir, up=(0, 0, 1)):
    d = np.asarray(view_dir, float)
    d = d / np.linalg.norm(d)
    right = np.cross(d, np.asarray(up, float))
    right /= np.linalg.norm(right)
    return right, np.cross(right, d), d


# ----------------------------------------------------------------------------
# model edges
# ----------------------------------------------------------------------------

def _loop_uv(loop) -> np.ndarray:
    pts = loop_points(loop, 0.2)
    return np.vstack([pts, pts[:1]])


def part_edges(part: SolidPart, step: float = 1.0) -> list[np.ndarray]:
    """3D world polylines of the real edges of a part (mm)."""
    edges: list[np.ndarray] = []
    prisms = part.prisms
    # cap planes shared by two layer prisms of the same panel (same frame, touching w levels)
    shared = {}
    if len(prisms) > 1:
        bounds = [unary_union([LineString(_loop_uv(lp)) for lp in [pr.outer] + pr.holes]) for pr in prisms]
        for i, a in enumerate(prisms):
            for j, b in enumerate(prisms):
                if i != j and a.frame.key() == b.frame.key():
                    for w in (a.w0, a.w1):
                        if abs(w - b.w0) < 1e-6 or abs(w - b.w1) < 1e-6:
                            shared.setdefault((i, round(w, 6)), []).append(bounds[j])

    for i, pr in enumerate(prisms):
        F = pr.frame
        for loop in [pr.outer] + pr.holes:
            uv = _loop_uv(loop)
            for w in (pr.w0, pr.w1):
                others = shared.get((i, round(w, 6)))
                if not others:
                    edges.append(F.to_world(np.column_stack([uv, np.full(len(uv), w)])))
                    continue
                # keep only the parts of this outline that are not also an outline of the
                # neighbouring layer (there the wall simply continues: no edge)
                dense = _resample(uv, step)
                other = unary_union(others)
                keep = shapely.distance(other, shapely.points(dense)) > 0.05
                for run in _runs(dense, keep):
                    run = np.asarray(LineString(run).simplify(0.02).coords)      # back to the real corners
                    edges.append(F.to_world(np.column_stack([run, np.full(len(run), w)])))
            for u, v, _ in loop:
                edges.append(F.to_world(np.array([[u, v, pr.w0], [u, v, pr.w1]])))
    return edges


def _resample(pts: np.ndarray, step: float) -> np.ndarray:
    seg = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(seg)])
    if s[-1] <= 0:
        return pts[:1]
    n = max(2, int(np.ceil(s[-1] / step)) + 1)
    t = np.linspace(0, s[-1], n)
    return np.column_stack([np.interp(t, s, pts[:, k]) for k in range(pts.shape[1])])


def _runs(pts: np.ndarray, mask: np.ndarray) -> list[np.ndarray]:
    out = []
    idx = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(int), [0]])))
    for a, b in zip(idx[::2], idx[1::2]):
        if b - a >= 2:
            out.append(pts[a:b])
    return out


# ----------------------------------------------------------------------------
# depth buffer
# ----------------------------------------------------------------------------

def _zbuffer(P: np.ndarray, Z: np.ndarray, W: int, H: int) -> np.ndarray:
    """P (m,3,2) pixel coords, Z (m,3) depth. Returns (H, W) min-depth buffer."""
    zb = np.full((H, W), np.inf)
    x0 = np.clip(np.floor(P[:, :, 0].min(1)).astype(int), 0, W - 1)
    x1 = np.clip(np.ceil(P[:, :, 0].max(1)).astype(int), 0, W - 1)
    y0 = np.clip(np.floor(P[:, :, 1].min(1)).astype(int), 0, H - 1)
    y1 = np.clip(np.ceil(P[:, :, 1].max(1)).astype(int), 0, H - 1)
    a, b, c = P[:, 0], P[:, 1], P[:, 2]
    det = (b[:, 1] - c[:, 1]) * (a[:, 0] - c[:, 0]) + (c[:, 0] - b[:, 0]) * (a[:, 1] - c[:, 1])
    for k in np.flatnonzero(np.abs(det) > 1e-9):
        xs = np.arange(x0[k], x1[k] + 1) + 0.5
        ys = np.arange(y0[k], y1[k] + 1) + 0.5
        gx, gy = np.meshgrid(xs, ys)
        l1 = ((b[k, 1] - c[k, 1]) * (gx - c[k, 0]) + (c[k, 0] - b[k, 0]) * (gy - c[k, 1])) / det[k]
        l2 = ((c[k, 1] - a[k, 1]) * (gx - c[k, 0]) + (a[k, 0] - c[k, 0]) * (gy - c[k, 1])) / det[k]
        l3 = 1 - l1 - l2
        inside = (l1 >= -1e-6) & (l2 >= -1e-6) & (l3 >= -1e-6)
        if not inside.any():
            continue
        z = l1 * Z[k, 0] + l2 * Z[k, 1] + l3 * Z[k, 2]
        z = np.where(inside, z, np.inf)
        sl = (slice(y0[k], y1[k] + 1), slice(x0[k], x1[k] + 1))
        np.minimum(zb[sl], z, out=zb[sl])
    return zb


def _max3(zb: np.ndarray) -> np.ndarray:
    pad = np.pad(zb, 1, constant_values=np.inf)
    H, W = zb.shape
    out = np.full_like(zb, -np.inf)
    for dy in range(3):
        for dx in range(3):
            np.maximum(out, pad[dy:dy + H, dx:dx + W], out=out)
    return out


# ----------------------------------------------------------------------------
# projection
# ----------------------------------------------------------------------------

def project(parts: list[SolidPart], view_dir, up=(0, 0, 1), offsets=None, resolution: int = 1400,
            hidden: bool = True):
    """Visible and hidden 2D polylines of the parts seen along view_dir."""
    right, upo, d = view_basis(view_dir, up)
    M = np.vstack([right, upo, d])           # world -> (u, v, depth)
    offsets = offsets or [(0, 0, 0)] * len(parts)

    tri_uvz, edges = [], []
    for pt, off in zip(parts, offsets):
        v, t = pt.mesh(coarse=True)
        vw = (v + np.asarray(off)) @ M.T
        tri_uvz.append(vw[t])
        for e in part_edges(pt):
            edges.append((e + np.asarray(off)) @ M.T)
    T = np.concatenate(tri_uvz)
    umin, vmin = T[:, :, 0].min(), T[:, :, 1].min()
    umax, vmax = T[:, :, 0].max(), T[:, :, 1].max()
    px = max(umax - umin, vmax - vmin) / resolution
    W = int((umax - umin) / px) + 3
    H = int((vmax - vmin) / px) + 3

    def to_px(uv):
        return np.column_stack([(uv[:, 0] - umin) / px + 1, (uv[:, 1] - vmin) / px + 1])

    P = np.stack([to_px(T[:, i, :2]) for i in range(3)], axis=1)
    zb = _max3(_zbuffer(P, T[:, :, 2], W, H))
    tol = 0.4 + 0.5 * px

    vis, hid = [], []
    for e in edges:
        s, is_vertex = _sample(e, px * 0.5)
        pp = to_px(s[:, :2])
        ix = np.clip(pp[:, 0].astype(int), 0, W - 1)
        iy = np.clip(pp[:, 1].astype(int), 0, H - 1)
        visible = _debounce(s[:, 2] <= zb[iy, ix] + tol, 6)
        vis += _vertex_runs(s[:, :2], is_vertex, visible, 2)
        if hidden:
            hid += _vertex_runs(s[:, :2], is_vertex, ~visible, 4)
    return vis, hid


def _debounce(mask: np.ndarray, k: int) -> np.ndarray:
    """Absorb visibility flips shorter than k samples (depth-buffer flicker along edges that lie
    flush with a face) into their neighbours, so edges come out as clean continuous runs."""
    m = mask.copy()
    for _ in range(3):
        idx = np.flatnonzero(np.diff(m.astype(np.int8))) + 1
        starts = np.concatenate([[0], idx])
        ends = np.concatenate([idx, [len(m)]])
        changed = False
        for a, b in zip(starts, ends):
            if b - a < k and a > 0 and b < len(m) and m[a - 1] == m[b]:
                m[a:b] = m[a - 1]
                changed = True
        if not changed:
            break
    return m


def _sample(pts: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
    """Dense samples along a polyline + a flag for samples that are original vertices."""
    out, flag = [], []
    for a, b in zip(pts[:-1], pts[1:]):
        n = max(1, int(np.ceil(np.linalg.norm(b[:2] - a[:2]) / step)))
        t = np.linspace(0, 1, n + 1)[:-1]
        out.append(a + t[:, None] * (b - a))
        f = np.zeros(n, bool)
        f[0] = True
        flag.append(f)
    out.append(pts[-1:])
    flag.append(np.array([True]))
    return np.vstack(out), np.concatenate(flag)


def _vertex_runs(uv: np.ndarray, is_vertex: np.ndarray, mask: np.ndarray, min_len: int) -> list:
    """Runs of `mask`, each reduced to its end points plus the original vertices inside it."""
    res = []
    idx = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(int), [0]])))
    for a, b in zip(idx[::2], idx[1::2]):
        if b - a < min_len:
            continue
        keep = is_vertex[a:b].copy()
        keep[0] = keep[-1] = True
        res.append([tuple(p) for p in uv[a:b][keep]])
    return res
