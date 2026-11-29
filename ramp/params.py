"""Design parameters for the modular 3-block dog ramp (solid-wood cabinets).

Blocks (standing at the floor end, facing the bed):
    A  front wedge   on the floor, height = lower_height
    B  rear box      on the floor, height = lower_height, behind A
    C  top wedge     stacked on B, from lower_height up to height (bed height)

All dimensions are in millimetres. Every value the customer (or you) can change
lives here, with its allowed range, so the web UI, the CLI and the export
pipeline all share one definition. Timber-derived sizes (housing depth, pins,
plates, pads) are calculated from the board thickness, not set one by one.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# density in g/cm3 (air-dry, approx.) for weight estimates
SPECIES = {"Oak": 0.71, "Beech": 0.72, "Ash": 0.68, "Walnut": 0.64, "Teak": 0.66, "Rubberwood": 0.60, "Pine": 0.50}
NOSE = 3.0          # thickness of the floor tip of each slope board (mm)
DADO_END_GAP = 0.5  # cross panels stop this far short of the housing bottom
PAD = (16.0, 3.0)   # anti-slip foot pad diameter, thickness
PLATE = (40.0, 60.0, 2.5)   # hook plate width (across), height, recess depth


def _ui(group: str, step: float = 1, unit: str = "mm", label: str | None = None):
    extra = {"group": group, "step": step, "unit": unit}
    if label:
        extra["label"] = label
    return extra


class RampParams(BaseModel):
    """Every adjustable input of the ramp."""

    model_config = ConfigDict(extra="forbid")

    # --- Overall size --------------------------------------------------
    height: float = Field(600, ge=300, le=1000, description="Bed height: top of the upper landing (wood surface)",
                          json_schema_extra=_ui("Overall size", 10, label="Bed height"))
    lower_height: float = Field(300, ge=150, le=600,
                                description="Height of the front wedge (A) and the rear box (B)",
                                json_schema_extra=_ui("Overall size", 10, label="Lower block height"))
    width: float = Field(400, ge=250, le=800, description="Overall width, outside of side panel to outside of side panel",
                         json_schema_extra=_ui("Overall size", 10, label="Width"))

    # --- Blocks ---------------------------------------------------------
    front_length: float = Field(750, ge=300, le=1500, description="Front wedge (A): length on the floor",
                                json_schema_extra=_ui("Blocks", 10, label="Front wedge length"))
    front_flat: float = Field(150, ge=0, le=600, description="Front wedge (A): flat top length. 0 = triangle",
                              json_schema_extra=_ui("Blocks", 5, label="Front wedge top flat"))
    rear_length: float = Field(750, ge=300, le=1500, description="Rear box (B) and top wedge (C): length",
                               json_schema_extra=_ui("Blocks", 10, label="Rear block length"))
    top_flat: float = Field(150, ge=0, le=600, description="Top wedge (C): flat landing at bed height. 0 = triangle",
                            json_schema_extra=_ui("Blocks", 5, label="Top wedge top flat"))
    side_lip: float = Field(15, ge=0, le=50, description="Side rails: how far the side panels stand above the walking surface",
                            json_schema_extra=_ui("Blocks", 1, label="Side rail height"))

    # --- Timber ---------------------------------------------------------
    species: Literal["Oak", "Beech", "Ash", "Walnut", "Teak", "Rubberwood", "Pine"] = Field(
        "Oak", description="Solid wood species (edge-glued solid panels)", json_schema_extra=_ui("Timber", unit="", label="Wood species"))
    thickness: Literal[15, 18, 20, 22, 26] = Field(
        18, description="Board thickness for all panels (standard edge-glued panel sizes)",
        json_schema_extra=_ui("Timber", label="Board thickness"))
    finish: str = Field("Hardwax oil, clear", description="Surface finish for the BOM and drawings",
                        json_schema_extra=_ui("Timber", unit="", label="Finish"))

    # --- Anti-slip tread ----------------------------------------------
    tread: Literal["rubber strips", "grooves", "wooden cleats", "none"] = Field(
        "rubber strips", description="Rubber strips glued into routed grooves, plain grooves, glued-on cleats, or none",
        json_schema_extra=_ui("Anti-slip tread", unit="", label="Tread style"))
    tread_pitch: float = Field(50, ge=25, le=150, description="Centre-to-centre spacing of the strips / grooves / cleats",
                               json_schema_extra=_ui("Anti-slip tread", 5, label="Spacing"))
    tread_width: float = Field(20, ge=6, le=40, description="Width of each strip / groove / cleat (along the slope)",
                               json_schema_extra=_ui("Anti-slip tread", 1, label="Width"))
    tread_depth: float = Field(3, ge=1, le=10, description="Groove depth (= rubber strip thickness), or cleat height",
                               json_schema_extra=_ui("Anti-slip tread", 0.5, label="Depth / height"))
    tread_on_flats: bool = Field(True, description="Also put the tread on the flat landings",
                                 json_schema_extra=_ui("Anti-slip tread", unit="", label="Tread on landings"))

    # --- Cabinet openings -------------------------------------------------
    opening_side: Literal["right", "left", "both", "none"] = Field(
        "right", description="Which long side gets the cabinet openings (right = right hand, facing the bed)",
        json_schema_extra=_ui("Cabinet openings", unit="", label="Opening side"))
    opening_margin: float = Field(35, ge=15, le=150, description="Solid border between the opening and the inner panels",
                                  json_schema_extra=_ui("Cabinet openings", 5, label="Border"))
    opening_radius: float = Field(30, ge=0, le=100, description="Corner radius of the openings",
                                  json_schema_extra=_ui("Cabinet openings", 1, label="Corner radius"))

    # --- Locking & feet --------------------------------------------------
    hook_plates: bool = Field(True, description="Lock the front wedge to the box with 2 pairs of recessed hook plates",
                              json_schema_extra=_ui("Locking & feet", unit="", label="Hook plates A to B"))
    foot_pads: bool = Field(True, description="3 mm anti-slip pads under the front wedge and the box",
                            json_schema_extra=_ui("Locking & feet", unit="", label="Anti-slip foot pads"))

    # --- CNC & nesting -------------------------------------------------
    sheet_length: float = Field(2440, ge=1000, le=3200, description="Stock panel length (grain direction)",
                                json_schema_extra=_ui("CNC & nesting", 10, label="Stock panel length"))
    sheet_width: float = Field(1220, ge=300, le=2100, description="Stock panel width",
                               json_schema_extra=_ui("CNC & nesting", 10, label="Stock panel width"))
    sheet_margin: float = Field(10, ge=0, le=50, description="Unused border around each stock panel",
                                json_schema_extra=_ui("CNC & nesting", 1, label="Panel edge margin"))
    part_gap: float = Field(12, ge=4, le=50, description="Gap between nested parts (cutter Ø + allowance)",
                            json_schema_extra=_ui("CNC & nesting", 1, label="Part gap"))
    keep_grain: bool = Field(True, description="Keep every part's grain along the stock panel length (no 90° rotation)",
                             json_schema_extra=_ui("CNC & nesting", unit="", label="Keep grain direction"))

    # --- Costing (optional) -------------------------------------------
    price_sheet: float = Field(0, ge=0, description="Price per stock panel (0 = no costing)",
                               json_schema_extra=_ui("Costing", 1, unit="$", label="Price / stock panel"))
    price_rubber_m: float = Field(0, ge=0, description="Rubber strip price per metre",
                                  json_schema_extra=_ui("Costing", 0.1, unit="$", label="Rubber strip / m"))
    price_hardware: float = Field(0, ge=0, description="Price of one hardware set (pins, hook plates, pads, screws)",
                                  json_schema_extra=_ui("Costing", 0.5, unit="$", label="Hardware set"))

    # --- Identification -------------------------------------------------
    project_name: str = Field("Modular Dog Ramp", json_schema_extra=_ui("Identification", unit="", label="Project name"))
    drawn_by: str = Field("", json_schema_extra=_ui("Identification", unit="", label="Drawn by"))
    revision: str = Field("A", json_schema_extra=_ui("Identification", unit="", label="Revision"))

    def config_id(self) -> str:
        """Short, stable ID for this exact configuration (used in file names)."""
        data = {k: (round(float(v), 4) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                for k, v in self.model_dump().items()}
        payload = json.dumps(data, sort_keys=True).encode()
        return "RMP-" + hashlib.sha1(payload).hexdigest()[:8].upper()


@dataclass
class Wedge:
    """Slope geometry of one wedge block (local coordinates: x along, z up, origin at the toe)."""
    length: float
    height: float
    flat: float              # 0 = triangle
    x_anchor: float          # where the slope's top line reaches the top
    angle_rad: float

    @property
    def angle_deg(self) -> float:
        return math.degrees(self.angle_rad)

    @property
    def triangle(self) -> bool:
        return self.flat <= 0


@dataclass
class Derived:
    """Values computed from the parameters (shared by every module)."""
    t: float                 # board thickness
    dado: float              # housing depth
    clearance: float
    insert: float            # how far cross panels go into the housings
    h1: float                # lower block height
    h2: float                # top wedge height
    inner_width: float
    span: float              # cross panel length across the width
    front: Wedge
    top: Wedge
    overall_length: float
    finished_height: float
    box_interior: tuple[float, float, float]
    pin_dia: float
    pin_length: float
    pin_hole_depth: float    # blind hole in the box lid
    density: float
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def angle_deg(self) -> float:      # steepest slope (for summaries)
        return max(self.front.angle_deg, self.top.angle_deg)


def _wedge(length: float, height: float, flat: float) -> Wedge:
    x_anchor = length - flat if flat > 0 else length
    a = math.atan2(height - NOSE, x_anchor) if x_anchor > 0 else math.pi / 2
    return Wedge(length, height, flat, x_anchor, a)


def derive(p: RampParams) -> Derived:
    t = float(p.thickness)
    dado = round(t / 3 * 2) / 2                       # ~1/3 of the board, to 0.5 mm
    ins = dado - DADO_END_GAP
    h1 = p.lower_height
    h2 = p.height - h1
    inner = p.width - 2 * t
    pin_dia = 8.0 if t < 18 else 10.0
    pin_len = 30.0
    pin_depth = t - 4
    d = Derived(
        t=t, dado=dado, clearance=0.3, insert=ins, h1=h1, h2=h2, inner_width=inner, span=inner + 2 * ins,
        front=_wedge(p.front_length, h1, p.front_flat), top=_wedge(p.rear_length, h2, p.top_flat),
        overall_length=p.front_length + p.rear_length,
        finished_height=p.height + (PAD[1] if p.foot_pads else 0.0),
        box_interior=(p.rear_length - 2 * t, inner, h1 - 2 * t),
        pin_dia=pin_dia, pin_length=pin_len, pin_hole_depth=pin_depth, density=SPECIES[p.species],
    )
    _check(p, d)
    return d


def _check(p: RampParams, d: Derived) -> None:
    t = d.t
    if d.h2 < 150:
        d.errors.append(f"The top wedge is only {d.h2:.0f} mm tall. Raise the bed height or lower the lower block "
                        f"(at least 150 mm each).")
    for name, w, flat_key in (("front wedge", d.front, "front_flat"), ("top wedge", d.top, "top_flat")):
        if 0 < w.flat < 3 * t:
            d.errors.append(f"The {name} top flat must be 0 (triangle) or at least {3 * t:.0f} mm.")
        if w.x_anchor < 150:
            d.errors.append(f"The {name} slope is only {w.x_anchor:.0f} mm long. Make the block longer or the top flat shorter.")
        elif w.angle_deg > 38:
            d.errors.append(f"The {name} slope is {w.angle_deg:.1f}°, too steep (max 38°). Make it longer or lower.")
        elif w.angle_deg > 30:
            d.warnings.append(f"The {name} slope is {w.angle_deg:.1f}°. Small or senior dogs manage best under ~30°.")
    if d.inner_width < 300:
        d.warnings.append(f"Walkway is {d.inner_width:.0f} mm wide. Under ~300 mm suits small dogs only.")
    if d.box_interior[2] < 200:
        d.warnings.append(f"Box interior is only {d.box_interior[2]:.0f} mm high: storage, or very small dogs.")
    if p.tread in ("rubber strips", "grooves"):
        if p.tread_width >= p.tread_pitch:
            d.errors.append("Tread width must be smaller than the tread spacing.")
        if p.tread_depth > t / 4:
            d.errors.append(f"Groove depth {p.tread_depth:g} mm is too deep for {t:g} mm boards (max {t / 4:g} mm).")
    elif p.tread == "wooden cleats" and p.tread_width >= p.tread_pitch:
        d.errors.append("Cleat width must be smaller than the cleat spacing.")
    # part sizes versus the stock panel are checked in geometry.build_design (real part sizes)


def load_params(path) -> RampParams:
    with open(path) as fh:
        return RampParams(**json.load(fh))
