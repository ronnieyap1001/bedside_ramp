"""3D model exports, built on the lightweight prism engine (no CAD kernel).

Writes STEP (exact B-rep), Rhino .3dm (native extrusions), STL and GLB, and
provides meshes for the web viewer.
"""
from __future__ import annotations

from pathlib import Path

from .mesh import web_meshes, write_glb, write_stl
from .rhino import write_3dm
from .solids import COLORS, SolidPart, build_solids
from .step_writer import write_step

Part3D = SolidPart
build_parts = build_solids

__all__ = ["COLORS", "Part3D", "build_parts", "export_3d", "web_meshes"]


def export_3d(parts: list[SolidPart], out_dir, stem: str = "ramp_assembly", title: str = "Bedside dog ramp") -> dict[str, str]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = {
        "step": out / f"{stem}.step",
        "3dm": out / f"{stem}.3dm",
        "stl": out / f"{stem}.stl",
        "glb": out / f"{stem}.glb",
    }
    write_step(parts, files["step"], title)
    write_3dm(parts, files["3dm"])
    write_stl(parts, files["stl"])
    write_glb(parts, files["glb"])
    return {k: str(v) for k, v in files.items()}
