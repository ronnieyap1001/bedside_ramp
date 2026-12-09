"""Bill of materials: panels by block, hardware, tread, consumables, plus a summary."""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .cnc import Nesting
from .geometry import Design
from .params import material_name


@dataclass
class BomLine:
    item: int
    part_no: str
    description: str
    category: str          # Panel / Linear / Sheet goods / Hardware / Consumable
    material: str
    spec: str              # thickness or section
    length: float | None   # mm
    width: float | None    # mm
    qty: float
    unit: str
    total: str = ""        # total quantity in purchase units (m², m)
    operations: str = ""
    cost: float | None = None
    block: str = ""


@dataclass
class Bom:
    lines: list[BomLine]
    summary: dict[str, object] = field(default_factory=dict)


def build_bom(design: Design, nesting: Nesting) -> Bom:
    p, d = design.params, design.derived
    lines: list[BomLine] = []
    item = 0

    def add(**kw):
        nonlocal item
        item += 1
        lines.append(BomLine(item=item, **kw))

    block_names = {b.code: b.name for b in design.blocks}
    for f in design.flats:
        w, h = f.size
        add(part_no=f.code, description=f"{f.name}", category="Panel", material=f.material, spec=f"{f.thickness:g} mm",
            length=round(w, 1), width=round(h, 1), qty=f.qty, unit="pc", total=f"{f.area_m2 * f.qty:.3f} m²",
            operations="; ".join(f.ops + [n for n in f.notes if "bevel" in n.lower()]),
            block=f"{f.block} {block_names.get(f.block, '')}".strip())

    carpet_cost = None
    for hw in design.hardware:
        cost = None
        if hw.code == "T3" and p.price_carpet_m2:
            cost = hw.qty * p.price_carpet_m2
            carpet_cost = cost
        add(part_no=hw.code, description=hw.description, category=hw.category, material=hw.material, spec=hw.spec,
            length=hw.length, width=None, qty=hw.qty, unit=hw.unit, total=hw.total or f"{hw.qty:g}",
            operations=hw.notes, cost=cost)

    # consumables, estimated from the surfaces
    wood_area = sum(f.area_m2 for f in design.flats)                     # one face of every panel
    oil_l = max(0.25, round(2 * wood_area * 2 / 20 * 4) / 4)            # both faces, 2 coats, ~20 m²/L
    add(part_no="K1", description="Wood glue for the housings", category="Consumable", material="PVA D3 (water resistant)",
        spec="", length=None, width=None, qty=1, unit="btl", total="0.5 L", operations="All housing joints; clamp 1 h")
    add(part_no="K2", description=f"Finish: {p.finish}", category="Consumable", material=p.finish, spec="",
        length=None, width=None, qty=oil_l, unit="L", total=f"{oil_l:g} L",
        operations=f"Sand 180 grit, break all edges R2, 2 coats (~{2 * wood_area:.1f} m² both faces)")
    if p.tread == "carpet":
        add(part_no="K3", description="Carpet adhesive", category="Consumable", material="Spray contact adhesive or carpet glue",
            spec="", length=None, width=None, qty=1, unit="can", total="1",
            operations="Glue the carpet to the slope board and landing after finishing")
        add(part_no="K4", description="Staples for the carpet ends", category="Consumable", material="Stainless steel",
            spec=f"{max(8, int(d.carpet + 4))} mm staples", length=None, width=None, qty=40, unit="pc", total="40",
            operations="Every 40 mm across the toe and the top end of each piece, plus a few along the sides")

    sheet_cost = nesting.sheets * p.price_sheet if p.price_sheet else None
    hw_cost = p.price_hardware if p.price_hardware else None
    costs = [c for c in (sheet_cost, carpet_cost, hw_cost) if c is not None]
    summary = {
        "Configuration ID": p.config_id(),
        "Revision": p.revision,
        "Blocks": "A front wedge, B rear box, C top wedge (stacked on B)",
        "Overall L × W × H (mm)": f"{d.overall_length:g} × {p.width:g} × {p.height:g}",
        "Finished height incl. pads and carpet (mm)": f"{d.finished_height:g}",
        "Lower blocks A/B height (mm)": f"{d.h1:g}",
        "Slopes front / top": f"{d.front.angle_deg:.1f}° / {d.top.angle_deg:.1f}°",
        "Top flats front / top (mm)": (f"{'triangle' if d.front.triangle else f'{p.front_flat:g}'} / "
                                       f"{'triangle' if d.top.triangle else f'{p.top_flat:g}'}"),
        "Walkway clear width (mm)": f"{d.inner_width:g}",
        "Box interior L × W × H (mm)": " × ".join(f"{v:g}" for v in d.box_interior),
        "Weight A / B / C (kg)": " / ".join(f"{b.weight_kg:.1f}" for b in design.blocks),
        "Total weight (kg)": f"{sum(b.weight_kg for b in design.blocks):.1f}",
        "Timber": f"{material_name(p)}; sides {d.ts:g} mm, walking boards {d.td:g} mm, other panels {d.tp:g} mm",
        "Timber schedule": (f"housings {d.dado:g} mm deep in the side panels (+{d.clearance:g} clearance); "
                            f"stopper cleat {d.tp:g} × {d.stop_height:g} on B's lid locates C"),
        "Anti-slip surface": (f"ribbed carpet {d.carpet:g} mm, {design.tread_pieces} pieces glued + stapled"
                              if p.tread == "carpet" else "none (bare wood)"),
        "Hand-holds": (f"{p.handhold_length:g} × {p.handhold_height:g} slots, front and rear of each block"
                       if p.handholds else "none"),
        "Cabinet openings": p.opening_side,
        "Panel area (m², one face)": f"{wood_area:.3f}",
        "Stock panels": (f"{nesting.describe()} ({p.sheet_length:g} × {p.sheet_width:g} mm, "
                         f"grain {'kept' if p.keep_grain else 'free'})"),
        "Stock utilisation": f"{nesting.utilisation * 100:.0f}%",
        "Material cost estimate": f"{sum(costs):.2f}" if costs else "(enter prices to estimate)",
    }
    if nesting.unplaced:
        summary["NOT NESTED (too big for stock)"] = ", ".join(nesting.unplaced)
    if d.warnings:
        summary["Warnings"] = " | ".join(d.warnings)
    return Bom(lines, summary)


COLUMNS = [
    ("Item", "item", 6), ("Part no.", "part_no", 10), ("Block", "block", 16), ("Description", "description", 30),
    ("Category", "category", 12), ("Material", "material", 20), ("Thk / section", "spec", 14),
    ("Length (mm)", "length", 12), ("Width (mm)", "width", 11), ("Qty", "qty", 6), ("Unit", "unit", 6),
    ("Total", "total", 16), ("Operations / notes", "operations", 58), ("Cost", "cost", 10),
]


def write_csv(bom: Bom, path: Path) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([c[0] for c in COLUMNS])
        for ln in bom.lines:
            w.writerow(["" if getattr(ln, a) is None else getattr(ln, a) for _, a, _ in COLUMNS])
        w.writerow([])
        for k, v in bom.summary.items():
            w.writerow([k, v])


def write_xlsx(bom: Bom, path: Path, design: Design) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "BOM"
    head_fill = PatternFill("solid", fgColor="2F3A45")
    thin = Side(style="thin", color="C9CED4")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    p = design.params

    ws["A1"] = f"{p.project_name} — Bill of Materials"
    ws["A1"].font = Font(size=14, bold=True)
    ws["A2"] = (f"Config {p.config_id()}  ·  Rev {p.revision}  ·  "
                f"{design.derived.overall_length:g} × {p.width:g} × {p.height:g} mm  ·  {p.species} {p.side_thickness:g}/{p.deck_thickness:g}/{p.panel_thickness:g} mm")
    ws["A2"].font = Font(color="555555")
    r0 = 4
    for ci, (title, _, width) in enumerate(COLUMNS, 1):
        c = ws.cell(row=r0, column=ci, value=title)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
        c.alignment = Alignment(vertical="center", wrap_text=True)
        c.border = border
        ws.column_dimensions[get_column_letter(ci)].width = width
    cat_fill = {"Panel": "F6EBDD", "Linear": "F3F0E6", "Sheet goods": "E9EAEC", "Hardware": "EEF2F6", "Consumable": "F4F4F4"}
    for ri, ln in enumerate(bom.lines, r0 + 1):
        for ci, (_, attr, _) in enumerate(COLUMNS, 1):
            v = getattr(ln, attr)
            c = ws.cell(row=ri, column=ci, value=v)
            c.border = border
            c.fill = PatternFill("solid", fgColor=cat_fill.get(ln.category, "FFFFFF"))
            c.alignment = Alignment(vertical="top", wrap_text=attr in ("operations", "description"))
            if attr == "cost" and v is not None:
                c.number_format = "#,##0.00"
    ws.freeze_panes = ws.cell(row=r0 + 1, column=1)
    ws.auto_filter.ref = f"A{r0}:{get_column_letter(len(COLUMNS))}{r0 + len(bom.lines)}"

    s = wb.create_sheet("Summary")
    s.column_dimensions["A"].width = 36
    s.column_dimensions["B"].width = 70
    s["A1"] = "Summary"
    s["A1"].font = Font(size=14, bold=True)
    for i, (k, v) in enumerate(bom.summary.items(), 3):
        s.cell(row=i, column=1, value=k).font = Font(bold=True)
        s.cell(row=i, column=2, value=v).alignment = Alignment(wrap_text=True)

    fs = wb.create_sheet("Fasteners")
    widths = (8, 48, 34, 12, 8, 56)
    for i, (title, w) in enumerate(zip(("Block", "Joint", "Fastener", "Size (mm)", "Qty", "Notes"), widths), 1):
        c = fs.cell(row=1, column=i, value=title)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = head_fill
        fs.column_dimensions[get_column_letter(i)].width = w
    for r, f in enumerate(design.fasteners, 2):
        for i, v in enumerate((f.block, f.joint, f.fastener, f.size, f.qty, f.notes), 1):
            fs.cell(row=r, column=i, value=v).border = border
    fs.freeze_panes = "A2"

    prm = wb.create_sheet("Parameters")
    prm.column_dimensions["A"].width = 24
    prm.column_dimensions["B"].width = 24
    prm.column_dimensions["C"].width = 70
    prm.append(["Parameter", "Value", "Description"])
    for cell in prm[1]:
        cell.font = Font(bold=True)
    fields = type(p).model_fields
    for k, v in p.model_dump().items():
        prm.append([k, v if v is None or isinstance(v, (str, int, float, bool)) else json.dumps(v),
                    fields[k].description or ""])
    wb.save(path)
