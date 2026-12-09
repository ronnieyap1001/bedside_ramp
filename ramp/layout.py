"""Where the blocks stand next to the bed (grid placement), a sample bed, and the size calculator.

Room coordinates: X and Y on the floor, Z up, in mm. The sample bed is fixed: it covers x 0..bed_width and
y 0..bed_length, its foot at y = 0 and its headboard at y = bed_length.

The blocks move as two units on the floor: "A" (the front wedge) and "BC" (the rear box B with the top
wedge C standing on it). Each unit has a placement [x, y, turn]: turn is 0/90/180/270° about a vertical
axis, and (x, y) is the corner of the turned footprint nearest the origin. The grid editor in the web page
sets these (it moves in 50 mm steps and snaps flush against the other unit or the bed); nothing here
changes the parts. The bed and the placement are preview-only.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from .geom2d import rect_loop
from .params import NOSE, PAD, RampParams, derive
from .solids import Frame, SolidPart, frame_xy, panel_prisms

MATTRESS = 230.0          # sample mattress thickness
HEADBOARD = (70.0, 520.0)  # thickness, height above the mattress top
GRID = 50.0               # grid step of the placement editor (mm)
FOOT_GAP = 300.0          # default: the ramp's side starts this far back from the foot of the bed
UNITS = ("A", "BC")
UNIT_OF = {"A": "A", "B": "BC", "C": "BC"}
UNIT_NAME = {"A": "A", "BC": "B + C"}


# ----------------------------------------------------------------------------
# block placement
# ----------------------------------------------------------------------------

def _rot(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = round(math.cos(a), 12), round(math.sin(a), 12)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def unit_boxes(p: RampParams) -> dict[str, tuple[float, float, float, float]]:
    """Footprint of each unit in assembly coordinates (x0, y0, x1, y1): A from its toe, B+C behind it."""
    LA, LB, W = p.front_length, p.rear_length, p.width
    return {"A": (0.0, 0.0, LA, W), "BC": (LA, 0.0, LA + LB, W)}


def default_placement(p: RampParams) -> dict[str, list[float]]:
    """Straight, end-on to the bed's long side (at x = 0): C's top landing against the bed, the ramp's side
    FOOT_GAP back from the foot of the bed."""
    LA, LB = p.front_length, p.rear_length
    return {"A": [-(LA + LB), FOOT_GAP, 0.0], "BC": [-LB, FOOT_GAP, 0.0]}


def placement(p: RampParams) -> dict[str, list[float]]:
    """The placement in use: the saved one, unit by unit, else the default. Turns snap to 90°."""
    out = default_placement(p)
    for u, v in (p.placement or {}).items():
        if u in out and isinstance(v, (list, tuple)) and len(v) == 3 and all(math.isfinite(float(c)) for c in v):
            out[u] = [float(v[0]), float(v[1]), float(round(float(v[2]) / 90) * 90 % 360)]
    return out


def _turned_box(box, turn):
    x0, y0, x1, y1 = box
    R = _rot(turn)[:2, :2]
    pts = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]]) @ R.T
    return pts.min(axis=0), pts.max(axis=0)


def unit_transforms(p: RampParams) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """(rotation, translation) per unit, mapping assembly coordinates to room coordinates."""
    boxes, out = unit_boxes(p), {}
    for u, (x, y, turn) in placement(p).items():
        lo, _ = _turned_box(boxes[u], turn)
        out[u] = (_rot(turn), np.array([x - lo[0], y - lo[1], 0.0]))
    return out


def block_transforms(p: RampParams) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    tf = unit_transforms(p)
    return {b: tf[u] for b, u in UNIT_OF.items()}


def footprints(p: RampParams) -> dict[str, tuple[float, float, float, float]]:
    """Each unit's footprint in the room (x0, y0, x1, y1)."""
    boxes, out = unit_boxes(p), {}
    for u, (x, y, turn) in placement(p).items():
        lo, hi = _turned_box(boxes[u], turn)
        out[u] = (x, y, x + hi[0] - lo[0], y + hi[1] - lo[1])
    return out


def bed_box(p: RampParams) -> tuple[float, float, float, float]:
    return 0.0, 0.0, p.bed_width, p.bed_length


def place(part: SolidPart, R: np.ndarray, t: np.ndarray) -> SolidPart:
    """A copy of the part moved by rotation R (about Z) and translation t; the explode vector turns with it."""
    if np.allclose(R, np.eye(3)) and not np.any(t):
        return part
    prisms = []
    for pr in part.prisms:
        f = pr.frame
        nf = Frame(tuple(float(c) for c in R @ np.asarray(f.origin) + t), tuple(float(c) for c in R @ np.asarray(f.U)),
                   tuple(float(c) for c in R @ np.asarray(f.V)))
        prisms.append(replace(pr, frame=nf))
    ex = tuple(float(c) for c in R @ np.asarray(part.explode))
    return SolidPart(part.code, part.name, part.material, prisms, ex, part.block, color=part.color)


def arranged(parts: list[SolidPart], p: RampParams) -> list[SolidPart]:
    tf = block_transforms(p)
    return [place(pt, *tf.get(pt.block, (np.eye(3), np.zeros(3)))) for pt in parts]


def _overlap(a, b, tol=1.0) -> bool:
    return a[0] < b[2] - tol and b[0] < a[2] - tol and a[1] < b[3] - tol and b[1] < a[3] - tol


def _dist_to_box(pt, box) -> float:
    dx = max(box[0] - pt[0], 0.0, pt[0] - box[2])
    dy = max(box[1] - pt[1], 0.0, pt[1] - box[3])
    return math.hypot(dx, dy)


@dataclass
class Fit:
    issues: list[str] = field(default_factory=list)     # blocks overlapping, landing away from the bed
    notes: list[str] = field(default_factory=list)      # A not hooked to B
    extent: tuple[float, float, float, float] = (0, 0, 0, 0)   # both units together


def placement_check(p: RampParams) -> Fit:
    """How the placed blocks fit: overlaps, the top landing against the bed, A hooked onto B's front.
    The web page runs the same checks live while the blocks move."""
    fp, bed, tf = footprints(p), bed_box(p), unit_transforms(p)
    fit = Fit()
    if _overlap(fp["A"], fp["BC"]):
        fit.issues.append("A and B + C overlap.")
    for u in UNITS:
        if _overlap(fp[u], bed):
            fit.issues.append(f"{UNIT_NAME[u]} overlaps the bed.")
    R, t = tf["BC"]
    top_end = R @ np.array([p.front_length + p.rear_length, p.width / 2, 0.0]) + t
    gap = _dist_to_box(top_end[:2], bed)
    if gap > 30:
        fit.issues.append(f"C's top landing is {gap:.0f} mm away from the bed: move B + C so its high end meets the bed.")
    RA, tA = tf["A"]
    a_back = RA @ np.array([p.front_length, p.width / 2, 0.0]) + tA
    b_front = R @ np.array([p.front_length, p.width / 2, 0.0]) + t
    if p.hook_plates and (np.linalg.norm(a_back - b_front) > 1 or not np.allclose(RA, R)):
        fit.notes.append("A is not standing against B's front, so the hook plates do not lock A to B.")
    xs = [fp[u][i] for u in UNITS for i in (0, 2)]
    ys = [fp[u][i] for u in UNITS for i in (1, 3)]
    fit.extent = (min(xs), min(ys), max(xs), max(ys))
    return fit


def arrangement_text(p: RampParams) -> str:
    pl = placement(p)
    straight = pl["A"][2] == pl["BC"][2]
    hooked = not any("hook plates" in n for n in placement_check(p).notes)
    if hooked:
        return "straight: A against B's front"
    return "A " + ("in line with" if straight else "turned 90° to") + " B + C, standing on its own"


# ----------------------------------------------------------------------------
# the sample bed
# ----------------------------------------------------------------------------

def _box(code, name, x0, y0, x1, y1, z0, z1, color, r=0.0) -> SolidPart:
    pr = panel_prisms(rect_loop(x0, y0, x1, y1, r), z0, z1, frame_xy((0.0, 0.0, 0.0)))
    return SolidPart(code, name, "bed", pr, (0, 0, 0), "BED", color=color)


def _hex(c: str, default=(0.6, 0.6, 0.6)) -> tuple[float, float, float]:
    try:
        c = c.lstrip("#")
        return tuple(int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except (ValueError, IndexError):
        return default


def bed_parts(p: RampParams) -> list[SolidPart]:
    """A plain sample bed: base, mattress, duvet, two pillows, headboard (boxes)."""
    frame, linen = _hex(p.bed_frame_color), _hex(p.bed_linen_color)
    mattress = (0.95, 0.94, 0.91)
    top = p.bed_height
    m = min(MATTRESS, top * 0.45)
    base_top = top - m
    bl, bw = p.bed_length, p.bed_width

    def box(code, name, u0, u1, v0, v1, z0, z1, color, r):
        """u: along the bed from the foot (0) to the head (bl); v: across (0..bw)."""
        return _box(code, name, v0, u0, v1, u1, z0, z1, color, r)

    ht, hh = HEADBOARD
    parts = [box("BED1", "Bed base", 0, bl, 0, bw, 0.0, base_top, frame, 20.0),
             box("BED2", "Mattress", 10, bl - 10, 10, bw - 10, base_top, top, mattress, 40.0),
             box("BED3", "Headboard", bl, bl + ht, -20, bw + 20, 0.0, top + hh, frame, 10.0),
             box("BED4", "Duvet", -25, 0.68 * bl, -25, bw + 25, top - 160, top + 35, linen, 30.0)]
    for i in (0, 1):
        c = bw * (0.27 + 0.46 * i)
        parts.append(box(f"BED{5 + i}", "Pillow", bl - 420, bl - 70, c - 0.2 * bw, c + 0.2 * bw, top, top + 120,
                         linen, 50.0))
    return parts


def room_warnings(p: RampParams) -> list[str]:
    """Advice about the ramp's height against the bed (preview only, not part of the production package).
    Placement problems are shown live by the grid editor."""
    d = derive(p)
    out = []
    diff = d.finished_height - p.bed_height
    if abs(diff) > 30:
        out.append(f"The top landing (with pads and carpet) is {abs(diff):.0f} mm {'above' if diff > 0 else 'below'} "
                   f"the mattress top. Use the size calculator, or set the bed height to "
                   f"{p.bed_height - d.pad - d.carpet:.0f}.")
    return out


def grid_info(p: RampParams) -> dict:
    """What the grid editor in the web page needs: unit footprints (assembly coordinates), the placement in
    use, the default, the bed rectangle and the grid step."""
    LA, LB, W = p.front_length, p.rear_length, p.width
    return {"step": GRID, "units": unit_boxes(p), "placement": placement(p), "default": default_placement(p),
            "bed": bed_box(p), "top_end": [LA + LB, W / 2], "hook": [LA, W / 2], "hook_plates": p.hook_plates}


# ----------------------------------------------------------------------------
# size calculator
# ----------------------------------------------------------------------------

DOGS = {
    # walkway width, landing at the top, landing at the middle, comfortable slope (deg)
    "small (under 10 kg)": dict(width=350, top_flat=300, front_flat=200, slope=20.0),
    "medium (10-25 kg)": dict(width=400, top_flat=400, front_flat=250, slope=22.0),
    "large (over 25 kg)": dict(width=500, top_flat=500, front_flat=300, slope=24.0),
}


def _up10(v: float) -> float:
    return math.ceil(v / 10 - 1e-9) * 10


def suggest(p: RampParams, dog: str = "medium (10-25 kg)", max_slope: float | None = None) -> dict:
    """Suggested block sizes for this bed and dog, with the overall length and how much floor it takes."""
    spec = DOGS.get(dog, DOGS["medium (10-25 kg)"])
    slope = max_slope or spec["slope"]
    pad = PAD[1] if p.foot_pads else 0.0
    carpet = p.carpet_thickness if p.tread == "carpet" else 0.0
    H = round((p.bed_height - pad - carpet) / 5) * 5                  # wood top of the upper landing
    h1 = round(H / 2 / 10) * 10
    h2 = H - h1 - pad
    W = spec["width"]
    front_flat, top_flat = spec["front_flat"], spec["top_flat"]
    tan = math.tan(math.radians(slope))
    run_a, run_c = (h1 - NOSE) / tan, (h2 - NOSE) / tan
    front_len = _up10(run_a + front_flat)
    rear_len = _up10(run_c + top_flat)
    sug = dict(height=H, lower_height=h1, width=W, front_length=front_len, front_flat=front_flat,
               rear_length=rear_len, top_flat=top_flat)
    d = derive(p.model_copy(update=sug))
    total = front_len + rear_len
    notes = [f"Overall ramp length (A + B) {total:g} mm, {W:g} mm wide, when A stands straight against B.",
             f"Top landing {top_flat:g} mm: room for the dog to stand fully before stepping onto the bed.",
             "Applying the sizes puts the blocks back in the default place (straight, end-on to the bed); "
             "move them on the grid afterwards."]
    if total > p.bed_length - FOOT_GAP:
        notes.append(f"Straight it is longer than the bed side less {FOOT_GAP:g} mm at the foot: turn A 90° beside B "
                     f"on the grid (the dog then needs a landing on A at least {W:g} mm long to turn).")
    return {
        "params": sug,
        "slopes": [round(d.front.angle_deg, 1), round(d.top.angle_deg, 1)],
        "overall_length": total,
        "along_bed": W,
        "into_room": total,
        "finished_height": d.finished_height,
        "errors": d.errors,
        "notes": notes,
    }
