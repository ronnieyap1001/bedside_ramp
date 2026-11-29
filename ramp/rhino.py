"""Native Rhino .3dm file (rhino3dm): capped extrusions with exact arcs, one layer per material."""
from __future__ import annotations

import rhino3dm as r3

from .solids import COLORS, Prism, SolidPart, arc_of
from .geometry import bulge_arc_mid

LAYER_NAMES = {"ply": "Plywood", "carpet": "Carpet", "cleat": "Cleats"}


def _profile_curve(loop) -> r3.Curve:
    """Closed planar curve in the local XY plane (u = x, v = z)."""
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
    h = pr.y1 - pr.y0
    ext = r3.Extrusion.Create(_profile_curve(pr.outer), h, True)
    if ext is None:
        return None
    for hole in pr.holes:
        ext.AddInnerProfile(_profile_curve(hole))
    # local (u, v, w) -> world (x = u, y = y1 - w, z = v); determinant +1 keeps it a valid solid
    xf = r3.Transform(1.0)
    xf.M00, xf.M01, xf.M02, xf.M03 = 1, 0, 0, 0
    xf.M10, xf.M11, xf.M12, xf.M13 = 0, 0, -1, pr.y1
    xf.M20, xf.M21, xf.M22, xf.M23 = 0, 1, 0, 0
    ext.Transform(xf)
    return ext


def write_3dm(parts: list[SolidPart], path) -> int:
    model = r3.File3dm()
    model.Settings.ModelUnitSystem = r3.UnitSystem.Millimeters
    layer_idx = {}
    for mat, name in LAYER_NAMES.items():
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
