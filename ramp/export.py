"""Run the whole pipeline for one configuration and package the results."""
from __future__ import annotations

import json
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .bom import Bom, build_bom, write_csv, write_xlsx
from .cnc import Nesting, export_cnc
from .drawings import export_drawings
from .geometry import Design, build_design
from .model3d import Part3D, build_parts, export_3d
from .layout import arranged, bed_parts
from .mesh import write_glb
from .params import RampParams, material_name


@dataclass
class ExportResult:
    folder: Path
    zip_path: Path
    files: list[Path]
    design: Design
    bom: Bom
    nesting: Nesting


def prepare(params: RampParams) -> tuple[Design, list[Part3D], Nesting, Bom]:
    from .cnc import nest
    design = build_design(params)
    parts = build_parts(design)
    nesting = nest(design)
    bom = build_bom(design, nesting)
    return design, parts, nesting, bom


def export_all(params: RampParams, out_root, drawings: bool = True) -> ExportResult:
    design, parts, _, bom = prepare(params)
    folder = Path(out_root) / params.config_id()
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)

    files: list[Path] = []
    files += [Path(f) for f in export_3d(parts, folder / "3d").values()]
    room = arranged(parts, params) + (bed_parts(params) if params.show_bed else [])
    write_glb(room, folder / "3d" / "ramp_with_bed.glb")
    files.append(folder / "3d" / "ramp_with_bed.glb")
    cnc_files, nesting = export_cnc(design, folder / "cnc")
    files += cnc_files
    (folder / "bom").mkdir()
    write_xlsx(bom, folder / "bom" / "bom.xlsx", design)
    write_csv(bom, folder / "bom" / "bom.csv")
    files += [folder / "bom" / "bom.xlsx", folder / "bom" / "bom.csv"]
    if drawings:
        files += export_drawings(design, parts, bom, nesting, folder / "drawings")
    pj = folder / "params.json"
    pj.write_text(json.dumps(params.model_dump(), indent=2))
    files.append(pj)
    readme = folder / "README.txt"
    readme.write_text(_package_readme(design, nesting))
    files.append(readme)

    zip_path = Path(out_root) / f"{params.config_id()}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            zf.write(f, f.relative_to(folder))
    return ExportResult(folder, zip_path, files, design, bom, nesting)


def _package_readme(design: Design, nesting: Nesting) -> str:
    p, d = design.params, design.derived
    lines = [
        f"{p.project_name} — production package {p.config_id()} rev {p.revision}",
        "",
        "3 solid-wood cabinet blocks: A front wedge, B rear box, C top wedge (stacks on B).",
        f"Overall {d.overall_length:g} L × {p.width:g} W × {p.height:g} H mm "
        f"(finished height incl. pads and carpet {d.finished_height:g})",
        f"Slopes {d.front.angle_deg:.1f}° (front) / {d.top.angle_deg:.1f}° (top), walkway {d.inner_width:g} mm",
        f"Timber: {material_name(p)}: sides {d.ts:g} mm, walking boards {d.td:g} mm, other panels {d.tp:g} mm",
        f"Stock panels {p.sheet_length:g} × {p.sheet_width:g}: {nesting.describe()}, grain along the length",
        "Weights A / B / C: " + " / ".join(f"{b.weight_kg:.1f}" for b in design.blocks) + " kg",
        "",
        "3d/        .3dm (native Rhino), STEP (any CAD), STL, GLB; ramp_with_bed.glb = arranged beside a sample bed",
        f"Arrangement: {p.layout}" + ("" if p.layout == "straight, end-on" else f", bed on the ramp's {p.bed_side}"),
        "cnc/       1:1 DXF per part (machining face up, grain along x) + nesting sheets. Layers:",
        "             CUT_OUTSIDE            profile, cutter outside",
        "             CUT_INSIDE             cabinet openings and hand-hold slots, cutter inside",
        f"             POCKET_{d.dado:g}MM             housings, {d.dado:g} mm deep",
        f"             POCKET_{2.5:g}MM            hook-plate recesses",
        "             DRILL_<d>MM            through clearance holes for the housing screws; countersink outside",
        "             BEVEL_NOCUT            saw bevel line (secondary saw operation)",
        "             GRAIN_NOCUT            grain direction",
        "             *_NOCUT                reference only",
        "drawings/  drawing_set_A3.pdf (assembly, exploded views, parts list, details, part sheets, nesting)",
        "bom/       Bill of materials (XLSX + CSV)",
        "params.json  exact inputs; regenerate with: python -m ramp export --params params.json",
    ]
    if d.warnings:
        lines += ["", "Design notes:"] + [f"  - {w}" for w in d.warnings]
    return "\n".join(lines) + "\n"
