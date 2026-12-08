"""Where the ramp stands next to the bed: block arrangement, a sample bed, and the size calculator.

Room coordinates are the assembly coordinates of B and C (X along B/C towards their high end, Y across,
Z up). Only A moves in the L arrangement: it turns 90° about a vertical axis and stands with its back
against one side panel of B, flush with B's front, so its landing is level with C's toe. B and C stand
end-on to the bed; A runs parallel to the bed edge.

The ramp can stand at the long side of the bed or at its foot (front) end. Nothing here changes the parts
except what the L itself needs (handled in geometry.py: hook plates on B's side panel, no rail on that side
of C next to A's landing). The bed is preview-only.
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
    if p.layout == "L":
        LA, W = p.front_length, p.width
        if p.bed_side == "right":     # A on B's right (-Y): its back against B's right side panel
            out["A"] = (_rot(90), np.array([LA + W, -LA, 0.0]))
        else:                         # A on B's left (+Y)
            out["A"] = (_rot(-90), np.array([LA, W + LA, 0.0]))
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
    along_bed: float          # length of the ramp along the bed edge it stands at
    into_room: float          # how far it sticks out from that edge
    bed: tuple[float, float, float, float]    # bed rectangle x0, y0, x1, y1
    head_space: float         # space left along the bed edge (negative = too long)
    bed_axis: str = "y"       # room axis of the bed's length (foot → head)
    head_sign: int = 1        # +1: the head is at the + end of that axis
    notes: list[str] = field(default_factory=list)


def ramp_box(p: RampParams) -> tuple[float, float, float, float]:
    LA, LB, W = p.front_length, p.rear_length, p.width
    if p.layout == "L":
        return (LA, -LA, LA + LB, W) if p.bed_side == "right" else (LA, 0.0, LA + LB, W + LA)
    return 0.0, 0.0, LA + LB, W


def edge_room(p: RampParams) -> float:
    """Length of bed edge the ramp may use: the side minus the gap kept at the foot, or the whole foot end."""
    return p.bed_length - p.foot_clearance if p.bed_edge == "side" else p.bed_width


def arrangement_text(p: RampParams) -> str:
    edge = "foot end" if p.bed_edge == "foot" else "side"
    if p.layout == "L":
        return f"L at the bed's {edge}: B and C end-on, A on their {p.bed_side}"
    if p.layout == "straight, alongside":
        return f"straight, alongside the bed's {edge}, bed on the ramp's {p.bed_side}"
    return f"straight, end-on to the bed's {edge}"


def footprint(p: RampParams) -> Footprint:
    x0, y0, x1, y1 = ramp_box(p)
    fc, bl, bw = p.foot_clearance, p.bed_length, p.bed_width
    alongside = p.layout == "straight, alongside"
    foot_edge = p.bed_edge == "foot"
    if alongside:                     # the bed edge runs along X, the bed beside the ramp in Y
        along, into = x1 - x0, y1 - y0
        left = p.bed_side == "left"
        if foot_edge:                 # foot end along the ramp (centred), bed length away from it in Y
            xc = (x0 + x1) / 2
            bed = (xc - bw / 2, y1, xc + bw / 2, y1 + bl) if left else (xc - bw / 2, y0 - bl, xc + bw / 2, y0)
            axis, sign = "y", (1 if left else -1)
        else:                         # long side along the ramp, the foot fc before the low end, head beyond
            foot = x0 - fc
            bed = (foot, y1, foot + bl, y1 + bw) if left else (foot, y0 - bw, foot + bl, y0)
            axis, sign = "x", 1
    else:                             # end-on and L: the bed edge runs along Y, the bed ahead of C's high end
        along, into = y1 - y0, x1 - x0
        if foot_edge:                 # foot end across the ramp (centred), bed length away in X
            yc = (y0 + y1) / 2
            bed = (x1, yc - bw / 2, x1 + bl, yc + bw / 2)
            axis, sign = "x", 1
        elif p.layout == "L" and p.bed_side == "left":     # A on +Y points to the foot: head towards -Y
            bed = (x1, y1 + fc - bl, x1 + bw, y1 + fc)
            axis, sign = "y", -1
        else:                         # low end (or A) towards the foot at -Y, fc short of it
            bed = (x1, y0 - fc, x1 + bw, y0 - fc + bl)
            axis, sign = "y", 1
    head = edge_room(p) - along
    edge = "foot end" if foot_edge else "side"
    notes = [f"{along:g} mm along the bed's {edge}, {into:g} mm out into the room."]
    return Footprint(x0, y0, x1, y1, along, into, bed, head, axis, sign, notes)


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
    bl, bw = p.bed_length, p.bed_width

    def box(code, name, u0, u1, v0, v1, z0, z1, color, r):
        """u: along the bed from the foot (0) to the head (bl); v: across (0..bw)."""
        if fp.bed_axis == "x":
            xs = (bx0 + u0, bx0 + u1) if fp.head_sign > 0 else (bx1 - u1, bx1 - u0)
            ys = (by0 + v0, by0 + v1)
        else:
            ys = (by0 + u0, by0 + u1) if fp.head_sign > 0 else (by1 - u1, by1 - u0)
            xs = (bx0 + v0, bx0 + v1)
        return _box(code, name, xs[0], ys[0], xs[1], ys[1], z0, z1, color, r)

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
    """Advice about how the ramp fits the bed (preview only, not part of the production package)."""
    d = derive(p)
    fp = footprint(p)
    out = []
    diff = d.finished_height - p.bed_height
    if abs(diff) > 30:
        out.append(f"The top landing (with pads and carpet) is {abs(diff):.0f} mm {'above' if diff > 0 else 'below'} "
                   f"the mattress top. Use the size calculator, or set the bed height to "
                   f"{p.bed_height - d.pad - d.carpet:.0f}.")
    if fp.head_space < 0:
        room = (f"the bed length minus the {p.foot_clearance:g} mm gap at the foot" if p.bed_edge == "side"
                else "the bed width")
        out.append(f"Along the bed the ramp needs {fp.along_bed:g} mm, {-fp.head_space:.0f} mm more than {room}. "
                   f"Try another arrangement or a shorter ramp.")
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
    l_mode = p.layout == "L"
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
    edge = "foot end" if p.bed_edge == "foot" else "side"
    avail = edge_room(p)
    room_txt = (f"bed {p.bed_length:g} minus {p.foot_clearance:g} mm kept clear at the foot" if p.bed_edge == "side"
                else "the bed width")
    notes.append(f"Overall ramp length (A + B) {total:g} mm.")
    notes.append(f"Along the bed's {edge}: {fp.along_bed:g} mm of the {avail:g} mm available ({room_txt}); "
                 f"{fp.into_room:g} mm out into the room.")
    if fp.head_space < 0:
        alt = []
        if p.layout == "straight, alongside":
            alt.append(f"the L needs only {front_len + W:g} mm along the bed")
            room, rise = avail - front_flat - top_flat, (h1 - NOSE) + (h2 - NOSE)
        else:                          # L (end-on always fits along)
            alt.append(f"straight end-on needs only {W:g} mm along the bed")
            room, rise = avail - W - front_flat, h1 - NOSE
        if room > 0:
            need = math.degrees(math.atan(rise / room))
            alt.append(f"a {need:.0f}° slope would fit" + (" (steep for most dogs)" if need > 30 else ""))
        notes.append("It does not fit: " + "; ".join(alt) + ".")
    else:
        notes.append(f"{fp.head_space:.0f} mm of the bed's {edge} left over.")
    if p.bed_edge == "side":
        notes.append("Keeping the low end back from the foot of the bed means nobody walks round the corner into it.")
    if l_mode:
        notes.append(f"In the L the dog turns where A's landing meets C's toe, so A's top flat is set to the ramp "
                     f"width ({W:g} mm).")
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
