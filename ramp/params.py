"""Design parameters for the bedside dog ramp.

All dimensions are in millimetres. Every value the customer (or you) can change
lives here, with its allowed range, so the web UI, the CLI and the export
pipeline all share one definition.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def _ui(group: str, step: float = 1, unit: str = "mm", label: str | None = None):
    extra = {"group": group, "step": step, "unit": unit}
    if label:
        extra["label"] = label
    return extra


class RampParams(BaseModel):
    """Every adjustable input of the ramp."""

    model_config = ConfigDict(extra="forbid")

    # --- Overall size --------------------------------------------------
    length: float = Field(1500, ge=600, le=2400, description="Overall footprint length (floor tip to bed end)",
                          json_schema_extra=_ui("Overall size", 10, label="Length"))
    height: float = Field(600, ge=200, le=1000, description="Height of the landing top (plywood surface, without carpet)",
                          json_schema_extra=_ui("Overall size", 10, label="Height"))
    width: float = Field(200, ge=150, le=800, description="Overall width, outside of side panel to outside of side panel",
                         json_schema_extra=_ui("Overall size", 10, label="Width"))
    landing_length: float = Field(250, ge=100, le=800, description="Flat landing length at the bed end",
                                  json_schema_extra=_ui("Overall size", 10, label="Landing length"))

    # --- Material & joinery -------------------------------------------
    thickness: float = Field(20, ge=9, le=30, description="Plywood sheet thickness",
                             json_schema_extra=_ui("Material & joinery", 0.5, label="Plywood thickness"))
    material: str = Field("Birch plywood", description="Sheet material name for the BOM",
                          json_schema_extra=_ui("Material & joinery", unit="", label="Sheet material"))
    dado_depth: float = Field(6, ge=0, le=12, description="Depth of the housing (dado) pockets in the side panels; 0 = plain butt joints",
                              json_schema_extra=_ui("Material & joinery", 0.5, label="Dado depth"))
    dado_clearance: float = Field(0.3, ge=0, le=1.5, description="Extra pocket width over sheet thickness for fit",
                                  json_schema_extra=_ui("Material & joinery", 0.05, label="Dado clearance"))
    side_lip: float = Field(0, ge=0, le=60, description="How far the side panels stand proud above the walking surface (side rail)",
                            json_schema_extra=_ui("Material & joinery", 1, label="Side rail lip"))
    include_base: bool = Field(True, description="Floor panel inside the cubby",
                               json_schema_extra=_ui("Material & joinery", unit="", label="Cubby floor panel"))
    screw_spacing: float = Field(150, ge=60, le=400, description="Max spacing of screws along each joint",
                                 json_schema_extra=_ui("Material & joinery", 5, label="Screw spacing"))
    screw_hole_dia: float = Field(4, ge=2, le=8, description="Pilot hole diameter drilled by the CNC in the side panels",
                                  json_schema_extra=_ui("Material & joinery", 0.5, label="Pilot hole Ø"))

    # --- Side window ----------------------------------------------------
    window: Literal["both", "left", "right", "none"] = Field("both", description="Which side panels get the cubby window",
                                                             json_schema_extra=_ui("Side window", unit="", label="Window on"))
    window_margin: float = Field(40, ge=15, le=200, description="Solid border between the window and the inner panels",
                                 json_schema_extra=_ui("Side window", 5, label="Window border"))
    window_radius: float = Field(25, ge=0, le=100, description="Corner radius of the window",
                                 json_schema_extra=_ui("Side window", 1, label="Window corner radius"))

    # --- Traction & finish --------------------------------------------
    cleat_spacing: float = Field(150, ge=60, le=400, description="Spacing of the traction cleats along the slope",
                                 json_schema_extra=_ui("Traction & finish", 5, label="Cleat spacing"))
    cleat_width: float = Field(20, ge=8, le=40, description="Cleat width (along the slope)",
                               json_schema_extra=_ui("Traction & finish", 1, label="Cleat width"))
    cleat_height: float = Field(8, ge=4, le=20, description="Cleat height above the carpet",
                                json_schema_extra=_ui("Traction & finish", 1, label="Cleat height"))
    cleat_material: str = Field("Pine strip", description="Cleat stock for the BOM",
                                json_schema_extra=_ui("Traction & finish", unit="", label="Cleat material"))
    carpet_thickness: float = Field(6, ge=2, le=15, description="Carpet pile thickness",
                                    json_schema_extra=_ui("Traction & finish", 0.5, label="Carpet thickness"))
    carpet_allowance: float = Field(50, ge=0, le=200, description="Extra carpet length for wrapping/trimming",
                                    json_schema_extra=_ui("Traction & finish", 5, label="Carpet allowance"))

    # --- CNC & nesting -------------------------------------------------
    sheet_length: float = Field(2440, ge=1000, le=3200, description="Stock sheet length",
                                json_schema_extra=_ui("CNC & nesting", 10, label="Sheet length"))
    sheet_width: float = Field(1220, ge=600, le=2100, description="Stock sheet width",
                               json_schema_extra=_ui("CNC & nesting", 10, label="Sheet width"))
    sheet_margin: float = Field(10, ge=0, le=50, description="Unused border around each sheet",
                                json_schema_extra=_ui("CNC & nesting", 1, label="Sheet edge margin"))
    part_gap: float = Field(12, ge=4, le=50, description="Gap between nested parts (cutter Ø + allowance)",
                            json_schema_extra=_ui("CNC & nesting", 1, label="Part gap"))

    # --- Costing (optional) -------------------------------------------
    price_sheet: float = Field(0, ge=0, description="Price per plywood sheet (0 = no costing)",
                               json_schema_extra=_ui("Costing", 1, unit="$", label="Price / sheet"))
    price_carpet_m2: float = Field(0, ge=0, description="Carpet price per m²",
                                   json_schema_extra=_ui("Costing", 0.5, unit="$", label="Carpet / m²"))
    price_cleat_m: float = Field(0, ge=0, description="Cleat stock price per metre",
                                 json_schema_extra=_ui("Costing", 0.1, unit="$", label="Cleat / m"))
    price_screw: float = Field(0, ge=0, description="Price per screw",
                               json_schema_extra=_ui("Costing", 0.01, unit="$", label="Screw each"))

    # --- Identification -------------------------------------------------
    project_name: str = Field("Bedside Dog Ramp", json_schema_extra=_ui("Identification", unit="", label="Project name"))
    drawn_by: str = Field("", json_schema_extra=_ui("Identification", unit="", label="Drawn by"))
    revision: str = Field("A", json_schema_extra=_ui("Identification", unit="", label="Revision"))

    def config_id(self) -> str:
        """Short, stable ID for this exact configuration (used in file names)."""
        data = {k: (round(float(v), 4) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)
                for k, v in self.model_dump().items()}
        payload = json.dumps(data, sort_keys=True).encode()
        return "RMP-" + hashlib.sha1(payload).hexdigest()[:8].upper()


@dataclass
class Derived:
    """Values computed from the parameters (shared by every module)."""

    angle_rad: float
    angle_deg: float
    run: float                 # horizontal run of the slope (length - landing)
    tip_offset: float          # the deck top line meets the floor this far before x=0 (nose is square cut)
    inner_width: float         # clear width between side panels
    panel_span: float          # length of cross panels (into the dados)
    deck_low_s: float          # distance along slope where the deck starts
    deck_high_s: float         # distance along slope where the deck ends (at the landing)
    deck_length: float
    finished_height: float     # height incl. carpet
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


DADO_END_GAP = 0.5  # cross panels stop this far short of the pocket bottom


def derive(p: RampParams) -> Derived:
    run = p.length - p.landing_length
    t = p.thickness
    # The deck's lower end is cut square to the deck, so its top edge starts at
    # x_off = t*cos²a/sin(a) along the virtual floor line. Solve so that the real
    # footprint (x = 0 .. length) matches the requested length exactly.
    x_off = 0.0
    a = math.atan2(p.height, run) if run > 0 else math.pi / 2
    for _ in range(50):
        a = math.atan2(p.height, run + x_off) if run > 0 else math.pi / 2
        x_off = t * math.cos(a) ** 2 / math.sin(a)
    inner = p.width - 2 * t
    span = inner + 2 * max(p.dado_depth - DADO_END_GAP, 0)
    low = t / math.tan(a)
    high = (run + x_off) / math.cos(a)
    d = Derived(
        angle_rad=a,
        angle_deg=math.degrees(a),
        run=run,
        tip_offset=x_off,
        inner_width=inner,
        panel_span=span,
        deck_low_s=low,
        deck_high_s=high,
        deck_length=high - low,
        finished_height=p.height + p.carpet_thickness,
    )
    _check(p, d)
    return d


def _check(p: RampParams, d: Derived) -> None:
    t = p.thickness
    if d.run <= 0:
        d.errors.append("Landing length must be shorter than the overall length.")
        return
    if p.dado_depth >= t * 0.6:
        d.errors.append(f"Dado depth {p.dado_depth:g} mm leaves too little side panel ({t:g} mm sheet). Keep it under {t*0.6:.1f} mm.")
    if d.inner_width < 80:
        d.errors.append(f"Clear width between sides is only {d.inner_width:.0f} mm. Increase the width.")
    if p.landing_length < t * 3:
        d.errors.append(f"Landing must be at least {t*3:.0f} mm long.")
    if d.angle_deg > 35:
        d.errors.append(f"Slope is {d.angle_deg:.1f}°, too steep for a dog ramp (max 35°). Increase the length or lower the height.")
    elif d.angle_deg > 28:
        d.warnings.append(f"Slope is {d.angle_deg:.1f}°. Small or senior dogs manage best under ~25°.")
    if d.inner_width < 300:
        d.warnings.append(f"Walkway is {d.inner_width:.0f} mm wide. Under ~300 mm suits small dogs only.")
    if p.cleat_spacing < p.cleat_width * 3:
        d.warnings.append("Cleats are very close together; consider a larger spacing.")
    if p.window != "none" and d.inner_width > 0:
        # the window is checked properly in geometry; this is a quick sanity check
        if p.height < 2 * (t + p.window_margin) + 60:
            d.warnings.append("Ramp is too low for a useful window; the window may be omitted.")


def load_params(path) -> RampParams:
    with open(path) as fh:
        return RampParams(**json.load(fh))
