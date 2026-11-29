"""Triangle meshes of prisms + STL / GLB writers (no CAD kernel needed)."""
from __future__ import annotations

import json
import struct

import mapbox_earcut as earcut
import numpy as np

import math

from .geometry import bulge_arc
from .solids import COLORS, Prism, SolidPart, loop_area


def loop_points(loop, tol: float = 0.1) -> np.ndarray:
    """Discretise a bulge loop so arcs deviate at most `tol` mm from the true curve."""
    pts = []
    k = len(loop)
    for i in range(k):
        x0, z0, b = loop[i]
        pts.append((x0, z0))
        if abs(b) > 1e-12:
            cx, cz, r, a0, sweep = bulge_arc(loop[i], loop[(i + 1) % k])
            step = 2 * math.acos(max(-1.0, 1 - tol / r)) if r > tol else math.pi / 2
            n = max(2, math.ceil(abs(sweep) / step))
            for j in range(1, n):
                a = a0 + sweep * j / n
                pts.append((cx + r * math.cos(a), cz + r * math.sin(a)))
    return np.asarray(pts, dtype=float)


def prism_mesh(pr: Prism, tol: float = 0.1, min_hole_area: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Vertices (n,3) and triangles (m,3) with outward-facing CCW winding.
    `min_hole_area` drops small holes (used for the coarse hidden-line depth mesh)."""
    holes = [h for h in pr.holes if abs(loop_area(h)) >= min_hole_area]
    loops = [loop_points(pr.outer, tol)] + [loop_points(h, tol) for h in holes]
    flat = np.vstack(loops)
    rings = np.cumsum([len(lp) for lp in loops]).astype(np.uint32)
    tri = earcut.triangulate_float64(flat, rings).reshape(-1, 3)
    n = len(flat)
    # fix 2D orientation of every cap triangle to CCW in (x, z)
    a, b, c = flat[tri[:, 0]], flat[tri[:, 1]], flat[tri[:, 2]]
    cross = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    tri[cross < 0] = tri[cross < 0][:, [0, 2, 1]]

    v0 = np.column_stack([flat[:, 0], np.full(n, pr.y0), flat[:, 1]])
    v1 = np.column_stack([flat[:, 0], np.full(n, pr.y1), flat[:, 1]])
    verts = np.vstack([v0, v1])
    tris = [tri, tri[:, [0, 2, 1]] + n]   # CCW in xz faces -Y (y0 cap); flipped faces +Y (y1 cap)
    start = 0
    for lp in loops:
        k = len(lp)
        i = np.arange(k) + start
        j = np.roll(i, -1)
        # wall quad p0(i,y0) q0(j,y0) q1(j,y1) p1(i,y1); outward = right of travel
        tris.append(np.column_stack([i, i + n, j + n]))
        tris.append(np.column_stack([i, j + n, j]))
        start += k
    return verts, np.vstack(tris).astype(np.int64)


def mesh_volume(verts: np.ndarray, tris: np.ndarray) -> float:
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


# ----------------------------------------------------------------------------
# writers
# ----------------------------------------------------------------------------

def write_stl(parts: list[SolidPart], path) -> None:
    chunks = []
    count = 0
    for pt in parts:
        v, t = pt.mesh()
        a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
        nrm = np.cross(b - a, c - a)
        ln = np.linalg.norm(nrm, axis=1, keepdims=True)
        nrm = np.divide(nrm, ln, out=np.zeros_like(nrm), where=ln > 0)
        rec = np.zeros(len(t), dtype=[("n", "<f4", 3), ("a", "<f4", 3), ("b", "<f4", 3), ("c", "<f4", 3), ("attr", "<u2")])
        rec["n"], rec["a"], rec["b"], rec["c"] = nrm, a, b, c
        chunks.append(rec.tobytes())
        count += len(t)
    with open(path, "wb") as fh:
        fh.write(b"Bedside dog ramp (mm)".ljust(80, b" "))
        fh.write(struct.pack("<I", count))
        for ch in chunks:
            fh.write(ch)


def write_glb(parts: list[SolidPart], path) -> None:
    """Binary glTF 2.0: one node + mesh per part, metres, Y-up, flat normals."""
    buf = bytearray()
    views, accessors, meshes, nodes, materials = [], [], [], [], []
    mat_index = {}
    for name, rgb in COLORS.items():
        mat_index[name] = len(materials)
        materials.append({"name": name, "pbrMetallicRoughness": {"baseColorFactor": [*rgb, 1.0],
                                                                "metallicFactor": 0.0, "roughnessFactor": 0.8}})
    for pt in parts:
        v, t = pt.mesh()
        tri_pts = v[t].reshape(-1, 3)                                # non-indexed for flat normals
        p = np.column_stack([tri_pts[:, 0], tri_pts[:, 2], -tri_pts[:, 1]]) / 1000.0
        a, b, c = p[0::3], p[1::3], p[2::3]
        nrm = np.cross(b - a, c - a)
        ln = np.linalg.norm(nrm, axis=1, keepdims=True)
        nrm = np.repeat(np.divide(nrm, ln, out=np.zeros_like(nrm), where=ln > 0), 3, axis=0)
        acc = []
        for arr, kind in ((p, "POSITION"), (nrm, "NORMAL")):
            data = arr.astype("<f4").tobytes()
            while len(buf) % 4:
                buf.append(0)
            views.append({"buffer": 0, "byteOffset": len(buf), "byteLength": len(data), "target": 34962})
            buf += data
            entry = {"bufferView": len(views) - 1, "componentType": 5126, "count": len(arr), "type": "VEC3"}
            if kind == "POSITION":
                entry["min"] = arr.min(axis=0).tolist()
                entry["max"] = arr.max(axis=0).tolist()
            accessors.append(entry)
            acc.append(len(accessors) - 1)
        meshes.append({"name": f"{pt.code} {pt.name}", "primitives": [
            {"attributes": {"POSITION": acc[0], "NORMAL": acc[1]}, "material": mat_index[pt.material]}]})
        nodes.append({"name": f"{pt.code} {pt.name}", "mesh": len(meshes) - 1})
    while len(buf) % 4:
        buf.append(0)
    gltf = {"asset": {"version": "2.0", "generator": "bedside-ramp"}, "scene": 0,
            "scenes": [{"nodes": list(range(len(nodes)))}], "nodes": nodes, "meshes": meshes,
            "materials": materials, "accessors": accessors, "bufferViews": views,
            "buffers": [{"byteLength": len(buf)}]}
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(buf)))
        fh.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        fh.write(struct.pack("<II", len(buf), 0x004E4942) + bytes(buf))


def web_meshes(parts: list[SolidPart]) -> list[dict]:
    """Triangle meshes for the Three.js viewer (positions in mm, Z up)."""
    out = []
    for pt in parts:
        v, t = pt.mesh()
        out.append({
            "code": pt.code,
            "name": pt.name,
            "material": pt.material,
            "color": "#%02x%02x%02x" % tuple(int(c * 255) for c in COLORS[pt.material]),
            "explode": list(pt.explode),
            "positions": np.round(v, 2).ravel().tolist(),
            "indices": t.ravel().tolist(),
        })
    return out
