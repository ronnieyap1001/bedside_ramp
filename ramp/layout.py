"""Where the ramp stands next to the bed: block arrangement, a sample bed, and the size calculator.

Room coordinates are the assembly coordinates of B and C (X along B/C towards their high end, Y across,
Z up). Only A moves in the L arrangement: it turns 90° about a vertical axis so that one of its side panels
stands against B's front panel, with its top flat (the landing) right in front of C's toe.

Nothing here changes the parts except what the arrangement itself needs (handled in geometry.py:
no rail and hook-plate recesses on A's side that touches B). The bed is preview-only.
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


# ----------------------------------------------------------------------------
# block placement
# ----------------------------------------------------------------------------

def _rot(deg: float) -> np.ndarray:
    a = math.radians(deg)
    c, s = round(math.cos(a), 12), round(math.sin(a), 12)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def block_transforms(p: RampParams) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """(rotation, translation) per block, mapping assembly coordinates to room coordinates."""
    eye, zero = np.eye(3), np.zeros(3)
    out = {"A": (eye, zero), "B": (eye, zero), "C": (eye, zero)}
    if p.layout.startswith("L"):
        LA, W = p.front_length, p.width
        if p.bed_side == "left":      # A's right side against B's front; A sticks out to -Y (away from the bed)
            out["A"] = (_rot(90), np.array([LA, W - LA, 0.0]))
        else:                         # A's left side against B's front; A sticks out to +Y
            out["A"] = (_rot(-90), np.array([LA - W, LA, 0.0]))
    return out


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


# ----------------------------------------------------------------------------
# footprint & the sample bed
# ----------------------------------------------------------------------------

@dataclass
class Footprint:
    x0: float
    y0: float
    x1: float
    y1: float
    along_bed: float          # length of the ramp along the bed side (0 for end-on)
    into_room: float          # how far it sticks out from the bed side
    bed: tuple[float, float, float, float]    # bed rectangle x0, y0, x1, y1
    head_space: float         # along-bed arrangements: space left at the head end (negative = too long)
    notes: list[str] = field(default_factory=list)


def footprint(p: RampParams) -> Footprint:
    LA, LB, W = p.front_length, p.rear_length, p.width
    L = LA + LB
    fc, bl, bw = p.foot_clearance, p.bed_length, p.bed_width
    if p.layout.startswith("L"):
        x0, x1 = LA - W, L
        y0, y1 = (W - LA, W) if p.bed_side == "left" else (0.0, LA)
    else:
        x0, x1, y0, y1 = 0.0, L, 0.0, W
    notes = []
    if p.layout == "straight, end-on":
        # C's high end meets the side of the bed; bed length runs along Y, foot end at y = -fc
        bed = (L, -fc, L + bw, -fc + bl)
        along, into = W, L
        head = bl - fc - W
        notes.append(f"The ramp sticks out {L:g} mm from the side of the bed.")
    else:
        foot = x0 - fc
        bed = (foot, W, foot + bl, W + bw) if p.bed_side == "left" else (foot, -bw, foot + bl, 0.0)
        along = x1 - x0
        into = (y1 - y0)
        head = bl - fc - along
        notes.append(f"{along:g} mm along the bed, {into:g} mm out into the room.")
    return Footprint(x0, y0, x1, y1, along, into, bed, head, notes)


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
    fp = footprint(p)
    bx0, by0, bx1, by1 = fp.bed
    frame, linen = _hex(p.bed_frame_color), _hex(p.bed_linen_color)
    mattress = (0.95, 0.94, 0.91)
    top = p.bed_height
    m = min(MATTRESS, top * 0.45)
    base_top = top - m
    end_on = p.layout == "straight, end-on"
    # along = the bed's length axis: Y for end-on, X otherwise; head at the far (+) end
    parts = [_box("BED1", "Bed base", bx0, by0, bx1, by1, 0.0, base_top, frame, 20.0),
             _box("BED2", "Mattress", bx0 + 10, by0 + 10, bx1 - 10, by1 - 10, base_top, top, mattress, 40.0)]
    ht, hh = HEADBOARD
    if end_on:
        L = by1 - by0
        parts.append(_box("BED3", "Headboard", bx0 - 20, by1, bx1 + 20, by1 + ht, 0.0, top + hh, frame, 10.0))
        parts.append(_box("BED4", "Duvet", bx0 - 25, by0 - 25, bx1 + 25, by0 + 0.68 * L, top - 160, top + 35, linen, 30.0))
        w = bx1 - bx0
        for i in (0, 1):
            cx = bx0 + w * (0.27 + 0.46 * i)
            parts.append(_box(f"BED{5 + i}", "Pillow", cx - 0.2 * w, by1 - 420, cx + 0.2 * w, by1 - 70, top, top + 120,
                              linen, 50.0))
    else:
        L = bx1 - bx0
        parts.append(_box("BED3", "Headboard", bx1, by0 - 20, bx1 + ht, by1 + 20, 0.0, top + hh, frame, 10.0))
        parts.append(_box("BED4", "Duvet", bx0 - 25, by0 - 25, bx0 + 0.68 * L, by1 + 25, top - 160, top + 35, linen, 30.0))
        w = by1 - by0
        for i in (0, 1):
            cy = by0 + w * (0.27 + 0.46 * i)
            parts.append(_box(f"BED{5 + i}", "Pillow", bx1 - 420, cy - 0.2 * w, bx1 - 70, cy + 0.2 * w, top, top + 120,
                              linen, 50.0))
    return parts


def room_warnings(p: RampParams) -> list[str]:
    """Advice about how the ramp fits the bed (preview only, not part of the production package)."""
    d = derive(p)
    fp = footprint(p)
    out = []
    diff = d.finished_height - p.bed_height
    if abs(diff) > 30:
        out.append(f"The top landing (with pads and carpet) is {abs(diff):.0f} mm {'above' if diff > 0 else 'below'} "
                   f"the mattress top. Use the size calculator, or set the bed height to "
                   f"{p.bed_height - d.pad - d.carpet:.0f}.")
    if p.layout != "straight, end-on" and fp.head_space < 0:
        out.append(f"Along the bed the ramp needs {fp.along_bed:g} mm, {-fp.head_space:.0f} mm more than the bed "
                   f"length minus the {p.foot_clearance:g} mm gap at the foot. Try the L arrangement or a shorter ramp.")
    return out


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
    """Suggested block sizes for this bed, dog and arrangement, with the overall length and how it fits."""
    spec = DOGS.get(dog, DOGS["medium (10-25 kg)"])
    slope = max_slope or spec["slope"]
    pad = PAD[1] if p.foot_pads else 0.0
    carpet = p.carpet_thickness if p.tread == "carpet" else 0.0
    H = round((p.bed_height - pad - carpet) / 5) * 5                  # wood top of the upper landing
    h1 = round(H / 2 / 10) * 10
    h2 = H - h1 - pad
    W = spec["width"]
    l_mode = p.layout.startswith("L")
    front_flat = max(spec["front_flat"], W) if l_mode else spec["front_flat"]
    top_flat = spec["top_flat"]
    tan = math.tan(math.radians(slope))
    run_a, run_c = (h1 - NOSE) / tan, (h2 - NOSE) / tan
    front_len = _up10(run_a + front_flat)
    rear_len = _up10(run_c + top_flat)
    sug = dict(height=H, lower_height=h1, width=W, front_length=front_len, front_flat=front_flat,
               rear_length=rear_len, top_flat=top_flat)
    q = p.model_copy(update=sug)
    fp = footprint(q)
    d = derive(q)
    notes = []
    total = front_len + rear_len
    if p.layout == "straight, end-on":
        notes.append(f"Overall length {total:g} mm, all of it sticking out from the side of the bed.")
    else:
        avail = p.bed_length - p.foot_clearance
        notes.append(f"Along the bed: {fp.along_bed:g} mm of the {avail:g} mm available "
                     f"(bed {p.bed_length:g} minus {p.foot_clearance:g} mm kept clear at the foot).")
        if fp.head_space < 0:
            alt = []
            if not l_mode:
                alt.append(f"the L arrangement needs only {W + rear_len:g} mm along the bed")
            # the slope that would just fit along the bed
            room = avail - (W if l_mode else front_flat) - top_flat
            rise = (h2 - NOSE) + (0 if l_mode else (h1 - NOSE))
            if room > 0:
                need = math.degrees(math.atan(rise / room))
                alt.append(f"a {need:.0f}° slope would fit" + (" (steep for most dogs)" if need > 30 else ""))
            notes.append("It does not fit: " + "; ".join(alt) + "." if alt else "It does not fit.")
        else:
            notes.append(f"{fp.head_space:.0f} mm left at the head end.")
        notes.append("Keeping the low end back from the foot of the bed means nobody walks round the corner into it.")
    if l_mode:
        notes.append(f"In the L the dog turns on A's top flat, so it is set to the ramp width ({W:g} mm).")
    notes.append(f"Top landing {top_flat:g} mm: room for the dog to stand fully before stepping onto the bed.")
    return {
        "params": sug,
        "slopes": [round(d.front.angle_deg, 1), round(d.top.angle_deg, 1)],
        "overall_length": total,
        "along_bed": fp.along_bed,
        "into_room": fp.into_room,
        "finished_height": d.finished_height,
        "errors": d.errors,
        "notes": notes,
    }
