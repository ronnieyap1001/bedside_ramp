"""3D solids (build123d / OpenCascade) built from the 2D design.

Exports STEP (opens in Rhino, Fusion, SolidWorks...), STL, GLB and a light
JSON mesh for the web viewer.
"""
from __future__ import annotations

from dataclasses import dataclass

from build123d import (Axis, Color, Compound, Cylinder, Edge, Face, Location, Solid, Vector, Wire,
                       export_gltf, export_step, export_stl, extrude)

from .geometry import BPt, Design, Pt, bulge_arc_mid

COLORS = {
    "ply": (0.85, 0.66, 0.42),
    "carpet": (0.20, 0.21, 0.23),
    "cleat": (0.93, 0.84, 0.66),
}


@dataclass
class Part3D:
    code: str
    name: str
    material: str          # ply / carpet / cleat
    solid: Solid
    explode: tuple[float, float, float]


def _xz(pts: list[Pt], y: float) -> list[Vector]:
    return [Vector(x, y, z) for x, z in pts]


def _poly_face(pts: list[Pt], y: float) -> Face:
    return Face(Wire.make_polygon(_xz(pts, y), close=True))


def _bulge_face(pts: list[BPt], y: float) -> Face:
    edges = []
    k = len(pts)
    for i in range(k):
        p0, p1 = pts[i], pts[(i + 1) % k]
        a, b = Vector(p0[0], y, p0[1]), Vector(p1[0], y, p1[1])
        if abs(p0[2]) > 1e-9:
            mx, mz = bulge_arc_mid(p0, p1)
            edges.append(Edge.make_three_point_arc(a, Vector(mx, y, mz), b))
        else:
            edges.append(Edge.make_line(a, b))
    return Face(Wire(edges))


def _prism(face: Face, y0: float, y1: float) -> Solid:
    return extrude(face, amount=y1 - y0, dir=(0, 1, 0)).solids()[0]


def build_parts(design: Design) -> list[Part3D]:
    p = design.params
    parts: list[Part3D] = []

    for sd in design.sides:
        solid = _prism(_poly_face(sd.profile, sd.y0), sd.y0, sd.y1)
        if p.dado_depth > 0:
            if sd.inner_y <= sd.y0 + 1e-6:      # pockets go +Y from the inner face
                py0, py1 = sd.inner_y, sd.inner_y + p.dado_depth
            else:                               # pockets go -Y from the inner face
                py0, py1 = sd.inner_y - p.dado_depth, sd.inner_y
            for pk in sd.pockets:
                solid = solid - _prism(_poly_face(pk, py0), py0, py1)
        if sd.window:
            solid = solid - _prism(_bulge_face(sd.window, sd.y0 - 1), sd.y0 - 1, sd.y1 + 1)
        r = p.screw_hole_dia / 2
        for hx, hz in sd.holes:
            cyl = Cylinder(r, sd.y1 - sd.y0 + 2).rotate(axis=Axis.X, angle=90)
            solid = solid - cyl.moved(Location((hx, (sd.y0 + sd.y1) / 2, hz)))
        parts.append(Part3D(sd.code, sd.name, "ply", _one_solid(solid), sd.explode))

    for s in design.slabs:
        parts.append(Part3D(s.code, s.name, "ply", _prism(_poly_face(s.section, s.y0), s.y0, s.y1), s.explode))

    ci = 0
    for tr in design.trims:
        if tr.kind == "cleat":
            ci += 1
            code, name = f"C1-{ci}", f"Cleat {ci}"
        else:
            code, name = "CP", "Carpet"
        parts.append(Part3D(code, name, tr.kind, _prism(_poly_face(tr.section, tr.y0), tr.y0, tr.y1), tr.explode))
    return parts


def _one_solid(shape) -> Solid:
    solids = shape.solids()
    return solids[0] if len(solids) == 1 else shape



def assembly(parts: list[Part3D]) -> Compound:
    children = []
    for pt in parts:
        s = pt.solid
        s.label = f"{pt.code} {pt.name}"
        s.color = Color(*COLORS[pt.material])
        children.append(s)
    return Compound(children=children, label="Bedside dog ramp")


def export_3d(parts: list[Part3D], out_dir, stem: str = "ramp_assembly") -> dict[str, str]:
    from pathlib import Path
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    comp = assembly(parts)
    files = {
        "step": out / f"{stem}.step",
        "stl": out / f"{stem}.stl",
        "glb": out / f"{stem}.glb",
    }
    export_step(comp, str(files["step"]))
    export_stl(comp, str(files["stl"]), tolerance=0.2, angular_tolerance=0.2)
    export_gltf(comp, str(files["glb"]), binary=True, linear_deflection=0.5, angular_deflection=0.3)
    return {k: str(v) for k, v in files.items()}


def web_meshes(parts: list[Part3D], tolerance: float = 0.5) -> list[dict]:
    """Flat triangle meshes for the Three.js viewer (positions in mm, Z up)."""
    out = []
    for pt in parts:
        verts, tris = pt.solid.tessellate(tolerance, 0.3)
        out.append({
            "code": pt.code,
            "name": pt.name,
            "material": pt.material,
            "color": "#%02x%02x%02x" % tuple(int(c * 255) for c in COLORS[pt.material]),
            "explode": list(pt.explode),
            "positions": [round(c, 2) for v in verts for c in (v.X, v.Y, v.Z)],
            "indices": [i for tri in tris for i in tri],
        })
    return out
