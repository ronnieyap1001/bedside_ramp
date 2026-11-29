"""Exact STEP AP214 writer for prisms (planar caps, planar / cylindrical walls).

Each prism becomes one MANIFOLD_SOLID_BREP named after its part, coloured by
material. Opens in Rhino, Fusion 360, SolidWorks, FreeCAD and other CAD tools.
"""
from __future__ import annotations

import datetime as _dt
import math

from .solids import COLORS, Prism, SolidPart, arc_of


def _f(v: float) -> str:
    s = f"{v:.6f}".rstrip("0")
    return s + "0" if s.endswith(".") else s


class _Step:
    def __init__(self):
        self.lines: list[str] = []

    def add(self, text: str) -> int:
        self.lines.append(text)
        return len(self.lines)

    def ref(self, i: int) -> str:
        return f"#{i}"

    def pt(self, x, y, z) -> int:
        return self.add(f"CARTESIAN_POINT('',({_f(x)},{_f(y)},{_f(z)}))")

    def dir(self, x, y, z) -> int:
        return self.add(f"DIRECTION('',({_f(x)},{_f(y)},{_f(z)}))")

    def axis(self, origin, z, x) -> int:
        return self.add(f"AXIS2_PLACEMENT_3D('',#{self.pt(*origin)},#{self.dir(*z)},#{self.dir(*x)})")

    def line(self, p, d, length) -> int:
        vec = self.add(f"VECTOR('',#{self.dir(*d)},{_f(length)})")
        return self.add(f"LINE('',#{self.pt(*p)},#{vec})")


def _prism_brep(s: _Step, pr: Prism, name: str) -> int:
    """Closed B-rep of one prism. Frame is right-handed (N = U x V): the w1 cap faces +N,
    the w0 cap faces -N, walls face the right-hand side of each loop's direction."""
    F = pr.frame
    N = F.N
    U = F.U

    def P(u, v, w):
        return F.point(u, v, w)

    loops = [pr.outer] + pr.holes
    V0, V1, EB, ET, EV = [], [], [], [], []
    for lp in loops:
        k = len(lp)
        v0 = [s.add(f"VERTEX_POINT('',#{s.pt(*P(u, v, pr.w0))})") for u, v, _ in lp]
        v1 = [s.add(f"VERTEX_POINT('',#{s.pt(*P(u, v, pr.w1))})") for u, v, _ in lp]
        eb, et, ev = [], [], []
        for i in range(k):
            j = (i + 1) % k
            u0, q0, b = lp[i]
            u1, q1, _ = lp[j]
            arc = arc_of(lp, i)
            for w, verts, store in ((pr.w0, v0, eb), (pr.w1, v1, et)):
                if arc is None:
                    ln = math.hypot(u1 - u0, q1 - q0)
                    crv = s.line(P(u0, q0, w), F.vector((u1 - u0) / ln, (q1 - q0) / ln), ln)
                    sense = ".T."
                else:
                    cu, cv, r, _, _ = arc
                    ax = s.axis(P(cu, cv, w), N, U)        # increasing angle = CCW in (u, v)
                    crv = s.add(f"CIRCLE('',#{ax},{_f(r)})")
                    sense = ".T." if b > 0 else ".F."
                store.append(s.add(f"EDGE_CURVE('',#{verts[i]},#{verts[j]},#{crv},{sense})"))
            ev.append(s.add(f"EDGE_CURVE('',#{v0[i]},#{v1[i]},#{s.line(P(u0, q0, pr.w0), N, pr.w1 - pr.w0)},.T.)"))
        V0.append(v0), V1.append(v1), EB.append(eb), ET.append(et), EV.append(ev)

    def oe(edge, fwd):
        return s.add(f"ORIENTED_EDGE('',*,*,#{edge},{'.T.' if fwd else '.F.'})")

    def bound(edge_refs, outer):
        el = s.add("EDGE_LOOP('',(" + ",".join(f"#{e}" for e in edge_refs) + "))")
        return s.add(f"{'FACE_OUTER_BOUND' if outer else 'FACE_BOUND'}('',#{el},.T.)")

    faces = []
    # w0 cap: normal -N, loops reversed
    bnds = [bound([oe(e, False) for e in reversed(EB[li])], li == 0) for li in range(len(loops))]
    plane = s.add(f"PLANE('',#{s.axis(P(0, 0, pr.w0), tuple(-c for c in N), U)})")
    faces.append(s.add("ADVANCED_FACE('',(" + ",".join(f"#{b}" for b in bnds) + f"),#{plane},.T.)"))
    # w1 cap: normal +N, loops in their own direction
    bnds = [bound([oe(e, True) for e in ET[li]], li == 0) for li in range(len(loops))]
    plane = s.add(f"PLANE('',#{s.axis(P(0, 0, pr.w1), N, U)})")
    faces.append(s.add("ADVANCED_FACE('',(" + ",".join(f"#{b}" for b in bnds) + f"),#{plane},.T.)"))
    # walls
    for li, lp in enumerate(loops):
        k = len(lp)
        for i in range(k):
            j = (i + 1) % k
            u0, q0, b = lp[i]
            u1, q1, _ = lp[j]
            arc = arc_of(lp, i)
            if arc is None:
                ln = math.hypot(u1 - u0, q1 - q0)
                du, dv = (u1 - u0) / ln, (q1 - q0) / ln
                surf = s.add(f"PLANE('',#{s.axis(P(u0, q0, pr.w0), F.vector(dv, -du), F.vector(du, dv))})")
                sense = ".T."
            else:
                cu, cv, r, _, _ = arc
                surf = s.add(f"CYLINDRICAL_SURFACE('',#{s.axis(P(cu, cv, pr.w0), N, U)},{_f(r)})")
                sense = ".T." if b > 0 else ".F."
            loop = [oe(EB[li][i], True), oe(EV[li][j], True), oe(ET[li][i], False), oe(EV[li][i], False)]
            faces.append(s.add(f"ADVANCED_FACE('',(#{bound(loop, True)}),#{surf},{sense})"))
    shell = s.add("CLOSED_SHELL('',(" + ",".join(f"#{f}" for f in faces) + "))")
    return s.add(f"MANIFOLD_SOLID_BREP('{name}',#{shell})")


def write_step(parts: list[SolidPart], path, title: str = "Bedside dog ramp") -> None:
    s = _Step()
    app = s.add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')")
    s.add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app})")
    pctx = s.add(f"PRODUCT_CONTEXT('',#{app},'mechanical')")
    pdctx = s.add(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app},'design')")
    mm = s.add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    rad = s.add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    sr = s.add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    unc = s.add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-04),#{mm},'distance_accuracy_value','confusion accuracy')")
    ctx = s.add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))"
                f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{mm},#{rad},#{sr}))REPRESENTATION_CONTEXT('Context #1','3D Context'))")

    styles = {}
    for mat, (r, g, b) in COLORS.items():
        col = s.add(f"COLOUR_RGB('{mat}',{_f(r)},{_f(g)},{_f(b)})")
        fill = s.add(f"FILL_AREA_STYLE('',(#{s.add(f'FILL_AREA_STYLE_COLOUR({chr(39)}{chr(39)},#{col})')}))")
        ssfa = s.add(f"SURFACE_STYLE_FILL_AREA(#{fill})")
        side = s.add(f"SURFACE_SIDE_STYLE('',(#{ssfa}))")
        usage = s.add(f"SURFACE_STYLE_USAGE(.BOTH.,#{side})")
        styles[mat] = s.add(f"PRESENTATION_STYLE_ASSIGNMENT((#{usage}))")

    breps, styled = [], []
    for pt in parts:
        for k, pr in enumerate(pt.prisms):
            nm = f"{pt.code} {pt.name}" + (f" [{k + 1}/{len(pt.prisms)}]" if len(pt.prisms) > 1 else "")
            bid = _prism_brep(s, pr, nm.replace("'", ""))
            breps.append(bid)
            styled.append(s.add(f"STYLED_ITEM('color',(#{styles[pt.material]}),#{bid})"))

    origin = s.axis((0, 0, 0), (0, 0, 1), (1, 0, 0))
    rep = s.add("ADVANCED_BREP_SHAPE_REPRESENTATION('" + title + "',(" +
                ",".join(f"#{i}" for i in [origin] + breps) + f"),#{ctx})")
    s.add("MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',(" +
          ",".join(f"#{i}" for i in styled) + f"),#{ctx})")
    prod = s.add(f"PRODUCT('{title}','{title}','',(#{pctx}))")
    pdf = s.add(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")
    pd = s.add(f"PRODUCT_DEFINITION('design','',#{pdf},#{pdctx})")
    pds = s.add(f"PRODUCT_DEFINITION_SHAPE('','',#{pd})")
    s.add(f"SHAPE_DEFINITION_REPRESENTATION(#{pds},#{rep})")
    s.add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#{prod}))")

    stamp = _dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    head = ["ISO-10303-21;", "HEADER;", f"FILE_DESCRIPTION(('{title}'),'2;1');",
            f"FILE_NAME('ramp_assembly.step','{stamp}',(''),(''),'bedside-ramp','bedside-ramp','');",
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));", "ENDSEC;", "DATA;"]
    body = [f"#{i}={t};" for i, t in enumerate(s.lines, 1)]
    with open(path, "w") as fh:
        fh.write("\n".join(head + body + ["ENDSEC;", "END-ISO-10303-21;", ""]))
