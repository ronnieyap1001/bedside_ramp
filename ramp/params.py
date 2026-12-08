"""Design parameters for the modular 3-block dog ramp (solid-wood cabinets).

Blocks (standing at the floor end, facing the bed):
    A  front wedge   on the floor, height = lower_height
    B  rear box      on the floor, height = lower_height, behind A
    C  top wedge     stacked on B, from lower_height up to height (bed height)

All dimensions are in millimetres. Every value the customer (or you) can change
lives here, with its allowed range, so the web UI, the CLI and the export
pipeline all share one definition. Timber-derived sizes (housing depth, stopper
cleat) are calculated from the three board thicknesses, not set one by one.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# density in g/cm3 (air-dry, approx.) for weight estimates
SPECIES = {"Oak": 0.71, "Beech": 0.72, "Ash": 0.68, "Walnut": 0.64, "Teak": 0.66, "Rubberwood": 0.60, "Pine": 0.50,
           "Poplar": 0.45, "Paulownia": 0.28, "Birch plywood": 0.68, "Poplar plywood": 0.45}
SpeciesName = Literal["Oak", "Beech", "Ash", "Walnut", "Teak", "Rubberwood", "Pine", "Poplar", "Paulownia",
                      "Birch plywood", "Poplar plywood"]
NOSE = 3.0          # thickness of the floor tip of each slope board (mm)
DADO_END_GAP = 0.5  # cross panels stop this far short of the housing bottom
PAD = (16.0, 3.0)   # anti-slip foot pad diameter, thickness (same pads under all three blocks)
STOP_CLEAR = 1.0    # clearance around the stopper cleat on B's lid
PLATE = (40.0, 60.0, 2.5)   # hook plate width (across), height, recess depth


PREVIEW_ONLY = {"foot_clearance", "bed_edge", "show_bed", "bed_height", "bed_length", "bed_width", "bed_frame_color", "bed_linen_color"}


def _ui(group: str, step: float = 1, unit: str = "mm", label: str | None = None):
    extra = {"group": group, "step": step, "unit": unit}
    if label:
        extra["label"] = label
    return extra


class RampParams(BaseModel):
    """Every adjustable input of the ramp."""

    model_config = ConfigDict(extra="forbid")

    # --- Overall size --------------------------------------------------
    height: float = Field(600, ge=300, le=1000, description="Top landing height (wood surface; pads and carpet add to it). "
                          "The size calculator sets it from the mattress height",
                          json_schema_extra=_ui("Overall size", 10, label="Top landing height"))
    lower_height: float = Field(300, ge=150, le=600,
                                description="Height of the front wedge (A) and the rear box (B)",
                                json_schema_extra=_ui("Overall size", 10, label="Lower block height"))
    width: float = Field(400, ge=200, le=800, description="Overall width, outside of side panel to outside of side panel",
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
    species: SpeciesName = Field(
        "Paulownia", description="Wood: edge-glued solid panels or plywood. Lighter woods make lighter blocks",
        json_schema_extra=_ui("Timber", unit="", label="Wood"))
    side_thickness: float = Field(
        15, ge=9, le=30, description="Side panels (they carry the load and hold the housings)",
        json_schema_extra=_ui("Timber", 1, label="Side panel thickness"))
    deck_thickness: float = Field(
        12, ge=9, le=30, description="Walking boards: slope boards and flat landings (carpet goes on top)",
        json_schema_extra=_ui("Timber", 1, label="Walking board thickness"))
    panel_thickness: float = Field(
        9, ge=6, le=30, description="All other panels: box lid, bottoms, fronts, backs, stopper cleat",
        json_schema_extra=_ui("Timber", 1, label="Other panel thickness"))
    finish: str = Field("Hardwax oil, clear", description="Surface finish for the BOM and drawings",
                        json_schema_extra=_ui("Timber", unit="", label="Finish"))

    # --- Anti-slip carpet ----------------------------------------------
    tread: Literal["carpet", "none"] = Field(
        "carpet", description="Anti-slip ribbed carpet glued and stapled onto the slopes and landings, or bare wood",
        json_schema_extra=_ui("Anti-slip surface", unit="", label="Walking surface"))
    carpet_thickness: float = Field(6, ge=3, le=12, description="Carpet thickness (ribbed needle-punch carpet is 5-8 mm)",
                                    json_schema_extra=_ui("Anti-slip surface", 0.5, label="Carpet thickness"))
    carpet_weight: float = Field(1500, ge=300, le=4000, description="Carpet weight per m² (from the supplier's data sheet)",
                                 json_schema_extra=_ui("Anti-slip surface", 50, unit="g/m²", label="Carpet weight"))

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
    foot_pads: bool = Field(True, description="3 mm anti-slip pads under all three blocks (C stands on B's lid)",
                            json_schema_extra=_ui("Locking & feet", unit="", label="Anti-slip foot pads"))

    joint_screws: bool = Field(True, description="Screw the side panels to every cross panel as well as gluing "
                               "(countersunk screws, CNC-drilled clearance holes)",
                               json_schema_extra=_ui("Locking & feet", unit="", label="Screws in the housings"))
    screw_pitch: float = Field(150, ge=60, le=300, description="Largest spacing between housing screws",
                               json_schema_extra=_ui("Locking & feet", 10, label="Screw spacing"))

    # --- Hand-holds ------------------------------------------------------
    handholds: bool = Field(True, description="Hand-hold cut-outs at the front and rear of every block, for carrying",
                            json_schema_extra=_ui("Hand-holds", unit="", label="Hand-holds"))
    handhold_length: float = Field(110, ge=80, le=160, description="Hand-hold slot length",
                                   json_schema_extra=_ui("Hand-holds", 5, label="Slot length"))
    handhold_height: float = Field(32, ge=25, le=45, description="Hand-hold slot height (fingers)",
                                   json_schema_extra=_ui("Hand-holds", 1, label="Slot height"))

    # --- Arrangement (relative to the bed) ------------------------------
    layout: Literal["straight, end-on", "straight, alongside", "L"] = Field(
        "straight, end-on", description="End-on: the top landing meets the bed and the dog walks straight on. "
        "Alongside: the whole ramp runs parallel to the bed edge and the dog steps sideways onto the bed. "
        "L: B and C stand end-on to the bed, A stands beside B parallel to the bed edge; the dog walks up A, "
        "steps across onto C and turns up it",
        json_schema_extra=_ui("Arrangement", unit="", label="Arrangement"))
    bed_edge: Literal["side", "foot"] = Field(
        "side", description="Which edge of the bed the ramp stands at: the long side, or the foot (front) end",
        json_schema_extra=_ui("Arrangement", unit="", label="Ramp at the bed's"))
    bed_side: Literal["left", "right"] = Field(
        "left", description="Alongside: which side of the ramp the bed is on. L: which side of B and C the front wedge "
        "A stands on. Both seen from the low end, facing up the ramp",
        json_schema_extra=_ui("Arrangement", unit="", label="Bed (alongside) / A (in the L) on the"))
    foot_clearance: float = Field(300, ge=0, le=1500, description="Keep the ramp's lowest end this far back from the "
                                  "foot of the bed, so nobody kicks it walking round the bed corner",
                                  json_schema_extra=_ui("Arrangement", 10, label="Gap to the foot of the bed"))

    # --- Bed (preview only) ------------------------------------------------
    show_bed: bool = Field(True, description="Show a sample bed in the 3D view and the room layout drawing",
                           json_schema_extra=_ui("Bed (preview)", unit="", label="Show bed"))
    bed_height: float = Field(610, ge=250, le=1100, description="Top of the mattress above the floor",
                              json_schema_extra=_ui("Bed (preview)", 10, label="Mattress top height"))
    bed_length: float = Field(2000, ge=1200, le=2400, description="Bed length, foot to headboard",
                              json_schema_extra=_ui("Bed (preview)", 10, label="Bed length"))
    bed_width: float = Field(1500, ge=700, le=2200, description="Bed width",
                             json_schema_extra=_ui("Bed (preview)", 10, label="Bed width"))
    bed_frame_color: str = Field("#6b5442", description="Bed frame and headboard colour",
                                 json_schema_extra={**_ui("Bed (preview)", unit="", label="Frame colour"), "widget": "color"})
    bed_linen_color: str = Field("#c9d6e3", description="Duvet and pillow colour",
                                 json_schema_extra={**_ui("Bed (preview)", unit="", label="Bedding colour"), "widget": "color"})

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
    price_carpet_m2: float = Field(0, ge=0, description="Anti-slip carpet price per m²",
                                   json_schema_extra=_ui("Costing", 0.1, unit="$", label="Carpet / m²"))
    price_hardware: float = Field(0, ge=0, description="Price of one hardware set (hook plates, pads, screws, staples)",
                                  json_schema_extra=_ui("Costing", 0.5, unit="$", label="Hardware set"))

    # --- Identification -------------------------------------------------
    project_name: str = Field("Modular Dog Ramp", json_schema_extra=_ui("Identification", unit="", label="Project name"))
    drawn_by: str = Field("", json_schema_extra=_ui("Identification", unit="", label="Drawn by"))
    revision: str = Field("A", json_schema_extra=_ui("Identification", unit="", label="Revision"))

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data):
        """Accept params.json files saved before the carpet / three-thickness revision."""
        if isinstance(data, dict):
            data = dict(data)
            if "thickness" in data:
                t = float(data.pop("thickness"))
                for k in ("side_thickness", "deck_thickness", "panel_thickness"):
                    data.setdefault(k, t)
            if data.get("tread") in ("rubber strips", "grooves", "wooden cleats"):
                data["tread"] = "carpet"
            data["layout"] = {"straight, along the bed": "straight, alongside",
                              "L, along the bed": "L"}.get(data.get("layout"), data.get("layout", "straight, end-on"))
            for k in ("tread_pitch", "tread_width", "tread_depth", "tread_on_flats", "price_rubber_m"):
                data.pop(k, None)
        return data

    def config_id(self) -> str:
        """Short, stable ID for this exact configuration (used in file names).
        Preview-only settings (the sample bed, where the ramp stands) do not change the ID."""
        data = {k: (round(float(v), 4) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                for k, v in self.model_dump().items() if k not in PREVIEW_ONLY}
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
    ts: float                # side panel thickness
    td: float                # walking board thickness (slope boards, top flats)
    tp: float                # other panels (lid, bottoms, fronts, backs, stopper cleat)
    dado: float              # housing depth (in the side panels)
    clearance: float
    insert: float            # how far cross panels go into the housings
    h1: float                # lower block height
    h2: float                # top wedge height
    pad: float               # foot pad thickness (0 = no pads)
    carpet: float            # carpet thickness (0 = bare wood)
    inner_width: float
    span: float              # cross panel length across the width
    front: Wedge
    top: Wedge
    overall_length: float
    finished_height: float
    box_interior: tuple[float, float, float]
    stop_height: float       # stopper cleat height above B's lid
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
    ts, td, tp = float(p.side_thickness), float(p.deck_thickness), float(p.panel_thickness)
    dado = round(ts / 3 * 2) / 2                      # ~1/3 of the side panel, to 0.5 mm
    ins = dado - DADO_END_GAP
    pad = PAD[1] if p.foot_pads else 0.0
    carpet = p.carpet_thickness if p.tread == "carpet" else 0.0
    h1 = p.lower_height
    h2 = p.height - h1 - pad                          # C stands on its own pads on B's lid
    inner = p.width - 2 * ts
    d = Derived(
        ts=ts, td=td, tp=tp, dado=dado, clearance=0.3, insert=ins, h1=h1, h2=h2, pad=pad, carpet=carpet,
        inner_width=inner, span=inner + 2 * ins,
        front=_wedge(p.front_length, h1, p.front_flat), top=_wedge(p.rear_length, h2, p.top_flat),
        overall_length=p.front_length + p.rear_length,
        finished_height=p.height + pad + carpet,
        box_interior=(p.rear_length - 2 * tp, inner, h1 - 2 * tp),
        stop_height=pad + tp - STOP_CLEAR, density=SPECIES[p.species],
    )
    _check(p, d)
    return d


def material_name(p: RampParams) -> str:
    return p.species if "plywood" in p.species else f"{p.species}, edge-glued solid panel"


def _check(p: RampParams, d: Derived) -> None:
    td = d.td
    if d.h2 < 150:
        d.errors.append(f"The top wedge is only {d.h2:.0f} mm tall. Raise the bed height or lower the lower block "
                        f"(at least 150 mm each).")
    for name, w in (("front wedge", d.front), ("top wedge", d.top)):
        if 0 < w.flat < 3 * td:
            d.errors.append(f"The {name} top flat must be 0 (triangle) or at least {3 * td:.0f} mm.")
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
    if d.inner_width / td > 40:
        d.warnings.append(f"{td:g} mm walking boards spanning {d.inner_width:.0f} mm may flex under a heavy dog. "
                          f"Use thicker walking boards or a narrower ramp.")
    if d.ts < 12 and "plywood" not in p.species:
        d.warnings.append(f"{d.ts:g} mm solid side panels leave only {d.ts - d.dado:g} mm behind the housings. "
                          f"12 mm or more is safer (or use plywood).")
    if p.layout.startswith("L") and p.front_flat < p.width:
        d.errors.append(f"In the L arrangement the dog turns at the front wedge's top flat: make it at least as long "
                        f"as the ramp is wide ({p.width:g} mm).")
    if p.tread == "carpet" and p.side_lip < d.carpet + 3:
        d.warnings.append(f"The side rails stand only {p.side_lip - d.carpet:g} mm above the carpet.")
    # part sizes versus the stock panel are checked in geometry.build_design (real part sizes)


def load_params(path) -> RampParams:
    with open(path) as fh:
        return RampParams(**json.load(fh))
