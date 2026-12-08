"""Native Rhino .3dm file (rhino3dm): capped extrusions with exact arcs, one layer per material."""
from __future__ import annotations

import rhino3dm as r3

from .geom2d import bulge_arc_mid
from .solids import COLORS, Prism, SolidPart, arc_of

LAYER_NAMES = {"wood": "Timber", "rubber": "Rubber strips", "steel": "Hardware", "dowel": "Pins",
               "pad": "Feet", "ply": "Plywood", "carpet": "Carpet", "cleat": "Cleats",
               "screw": "Screws", "bed": "Sample bed"}


def _profile_curve(loop) -> r3.Curve:
    """Closed planar curve in the local XY plane (x = u, y = v)."""
    pc = r3.PolyCurve()
    k = len(loop)
    for i in range(k):
        x0, z0, _ = loop[i]
        x1, z1, _ = loop[(i + 1) % k]
        if arc_of(loop, i) is None:
            pc.Append(r3.LineCurve(r3.Point3d(x0, z0, 0), r3.Point3d(x1, z1, 0)))
        else:
            mx, mz = bulge_arc_mid(loop[i], loop[(i + 1) % k])
            pc.Append(r3.ArcCurve.CreateFromArc(r3.Arc(r3.Point3d(x0, z0, 0), r3.Point3d(mx, mz, 0), r3.Point3d(x1, z1, 0))))
    return pc


def _extrusion(pr: Prism) -> r3.Extrusion | None:
    h = pr.w1 - pr.w0
    # Define the path and "up" explicitly: the profile plane is then exactly the local XY plane
    # (origin 0,0; x = +X). Extrusion.Create() derives the plane from the outer curve's first
    # point and direction, and AddInnerProfile() reads holes in THAT plane, which misplaces
    # holes whenever the outline does not start at (0,0) heading +X.
    ext = r3.Extrusion()
    if not ext.SetPathAndUp(r3.Point3d(0, 0, 0), r3.Point3d(0, 0, h), r3.Vector3d(0, 1, 0)):
        return None
    if not ext.SetOuterProfile(_profile_curve(pr.outer), True):
        return None
    for hole in pr.holes:
        ext.AddInnerProfile(_profile_curve(hole))
    # local (x, y, z) = (u, v, w - w0) -> world = O + u U + v V + (w0 + z) N.
    # Columns U, V, N of a right-handed frame: determinant +1 keeps it a valid solid.
    F = pr.frame
    U, V, N = F.U, F.V, F.N
    T = F.point(0.0, 0.0, pr.w0)
    xf = r3.Transform(1.0)
    xf.M00, xf.M01, xf.M02, xf.M03 = U[0], V[0], N[0], T[0]
    xf.M10, xf.M11, xf.M12, xf.M13 = U[1], V[1], N[1], T[1]
    xf.M20, xf.M21, xf.M22, xf.M23 = U[2], V[2], N[2], T[2]
    ext.Transform(xf)
    return ext


def write_3dm(parts: list[SolidPart], path) -> int:
    model = r3.File3dm()
    model.Settings.ModelUnitSystem = r3.UnitSystem.Millimeters
    layer_idx = {}
    used = {pt.material for pt in parts}
    for mat, name in LAYER_NAMES.items():
        if mat not in used:
            continue
        lay = r3.Layer()
        lay.Name = name
        lay.Color = tuple(int(c * 255) for c in COLORS[mat]) + (255,)
        layer_idx[mat] = model.Layers.Add(lay)
    count = 0
    for pt in parts:
        for k, pr in enumerate(pt.prisms):
            ext = _extrusion(pr)
            if ext is None:
                continue
            attr = r3.ObjectAttributes()
            attr.LayerIndex = layer_idx[pt.material]
            attr.Name = f"{pt.code} {pt.name}" + (f" [{k + 1}/{len(pt.prisms)}]" if len(pt.prisms) > 1 else "")
            model.Objects.AddExtrusion(ext, attr)
            count += 1
    model.Write(str(path), 7)
    return count
