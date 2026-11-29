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
from .params import RampParams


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
        f"Overall {p.length:g} L × {p.width:g} W × {p.height:g} H mm (finished height incl. carpet {d.finished_height:g})",
        f"Slope {d.angle_deg:.1f}°, walkway clear width {d.inner_width:g} mm",
        f"Plywood {p.thickness:g} mm {p.material}: {nesting.sheets} sheet(s) {p.sheet_length:g} × {p.sheet_width:g}",
        "",
        "3d/        .3dm (native Rhino), STEP (any CAD), STL, GLB",
        "cnc/       1:1 DXF per part + nesting sheets. Layers:",
        "             CUT_OUTSIDE  profile, cutter outside",
        "             CUT_INSIDE   window, cutter inside",
        f"             POCKET_{p.dado_depth:g}MM  dado pocket, {p.dado_depth:g} mm deep from top face",
        f"             DRILL_{p.screw_hole_dia:g}MM  through pilot holes",
        "             *_NOCUT      reference only",
        "drawings/  drawing_set_A3.pdf (assembly, exploded view, part details, nesting) + assembly DXF",
        "bom/       Bill of materials (XLSX + CSV)",
        "params.json  exact inputs; regenerate with: python -m ramp export --params params.json",
    ]
    if d.warnings:
        lines += ["", "Design notes:"] + [f"  - {w}" for w in d.warnings]
    return "\n".join(lines) + "\n"
