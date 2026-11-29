"""Bill of materials: panels, linear stock, carpet, hardware, plus a summary."""
from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .cnc import Nesting
from .geometry import Design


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


@dataclass
class Bom:
    lines: list[BomLine]
    summary: dict[str, object] = field(default_factory=dict)


def build_bom(design: Design, nesting: Nesting) -> Bom:
    p = design.params
    lines: list[BomLine] = []
    item = 0

    def add(**kw):
        nonlocal item
        item += 1
        lines.append(BomLine(item=item, **kw))

    for f in design.flats:
        w, h = f.size
        ops = ["CNC profile"]
        if f.cutouts:
            ops.append("window cut-out")
        if f.pockets:
            ops.append(f"{len(f.pockets)} dado pockets {f.pocket_depth:g} mm deep")
        if f.holes:
            ops.append(f"{len(f.holes)} × Ø{f.holes[0][2]:g} pilot holes, countersink outer face")
        add(part_no=f.code, description=f.name, category="Panel", material=f.material, spec=f"{f.thickness:g} mm",
            length=round(w, 1), width=round(h, 1), qty=f.qty, unit="pc",
            total=f"{f.area_m2 * f.qty:.3f} m²", operations="; ".join(ops))

    cleat_total_m = design.cleat_count * design.cleat_length / 1000
    add(part_no="C1", description="Traction cleat", category="Linear", material=p.cleat_material,
        spec=f"{p.cleat_width:g} × {p.cleat_height:g} mm", length=round(design.cleat_length, 1), width=None,
        qty=design.cleat_count, unit="pc", total=f"{cleat_total_m:.2f} m",
        operations="Cut to length, round over top edges, fix over carpet",
        cost=cleat_total_m * p.price_cleat_m if p.price_cleat_m else None)

    carpet_m2 = design.carpet_length * design.carpet_width / 1e6
    add(part_no="CP1", description="Carpet, deck + landing (one piece)", category="Sheet goods",
        material="Needle-punch carpet", spec=f"{p.carpet_thickness:g} mm", length=round(design.carpet_length),
        width=round(design.carpet_width), qty=1, unit="pc", total=f"{carpet_m2:.3f} m²",
        operations=f"Includes {p.carpet_allowance:g} mm trim allowance; wrap over floor nose",
        cost=carpet_m2 * p.price_carpet_m2 if p.price_carpet_m2 else None)

    spare = math.ceil(design.screw_count * 0.1)
    add(part_no="H1", description="Countersunk wood screw, side panels", category="Hardware", material="Zinc steel",
        spec="4 × 40 mm", length=None, width=None, qty=design.screw_count, unit="pc",
        total=f"{design.screw_count} + {spare} spare", operations="Through CNC pilot holes into panel edges",
        cost=(design.screw_count + spare) * p.price_screw if p.price_screw else None)
    add(part_no="H2", description="Countersunk wood screw, cleats", category="Hardware", material="Zinc steel",
        spec="3.5 × 25 mm", length=None, width=None, qty=design.cleat_count * 2, unit="pc",
        total=f"{design.cleat_count * 2}", operations="2 per cleat, through carpet into deck",
        cost=design.cleat_count * 2 * p.price_screw if p.price_screw else None)
    add(part_no="H3", description="Felt / anti-slip pad", category="Hardware", material="Rubber-felt",
        spec="Ø20 mm", length=None, width=None, qty=4, unit="pc", total="4", operations="Under side panels")
    add(part_no="K1", description="Wood glue (PVA)", category="Consumable", material="PVA D3",
        spec="250 ml", length=None, width=None, qty=1, unit="btl", total="1", operations="All dado joints")
    add(part_no="K2", description="Carpet adhesive / staples", category="Consumable", material="Contact adhesive",
        spec="", length=None, width=None, qty=1, unit="set", total="1", operations="Carpet to deck & landing")

    sheet_cost = nesting.sheets * p.price_sheet if p.price_sheet else None
    ply_area = sum(f.area_m2 * f.qty for f in design.flats)
    costs = [c for c in [sheet_cost] + [ln.cost for ln in lines] if c is not None]
    d = design.derived
    summary = {
        "Configuration ID": p.config_id(),
        "Revision": p.revision,
        "Overall L × W × H (mm)": f"{p.length:g} × {p.width:g} × {p.height:g}",
        "Finished height incl. carpet (mm)": f"{d.finished_height:g}",
        "Slope angle": f"{d.angle_deg:.1f}°",
        "Walkway clear width (mm)": f"{d.inner_width:g}",
        "Deck length along slope (mm)": f"{d.deck_length:.1f}",
        "Plywood": f"{p.thickness:g} mm {p.material}",
        "Plywood part area (m²)": f"{ply_area:.3f}",
        "Stock sheets": f"{nesting.sheets} × {p.sheet_length:g} × {p.sheet_width:g} mm",
        "Sheet utilisation": f"{nesting.utilisation * 100:.0f}%",
        "Screws total": design.screw_count + design.cleat_count * 2,
        "Material cost estimate": f"{sum(costs):.2f}" if costs else "(enter prices to estimate)",
    }
    if p.price_sheet:
        summary["  of which plywood sheets"] = f"{sheet_cost:.2f}"
    if nesting.unplaced:
        summary["NOT NESTED (too big for sheet)"] = ", ".join(nesting.unplaced)
    for w in d.warnings:
        summary.setdefault("Warnings", "")
        summary["Warnings"] = (summary["Warnings"] + " | " if summary["Warnings"] else "") + w
    return Bom(lines, summary)


COLUMNS = [
    ("Item", "item", 6), ("Part no.", "part_no", 10), ("Description", "description", 34),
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
    ws["A2"] = f"Config {p.config_id()}  ·  Rev {p.revision}  ·  {p.length:g} × {p.width:g} × {p.height:g} mm"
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

    prm = wb.create_sheet("Parameters")
    prm.column_dimensions["A"].width = 24
    prm.column_dimensions["B"].width = 24
    prm.column_dimensions["C"].width = 70
    prm.append(["Parameter", "Value", "Description"])
    for cell in prm[1]:
        cell.font = Font(bold=True)
    fields = type(p).model_fields
    for k, v in p.model_dump().items():
        prm.append([k, v, fields[k].description or ""])
    wb.save(path)
