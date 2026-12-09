"""Web configurator API: adjust parameters, preview in 3D, export the production package.

On Vercel the page in public/ is served by the CDN and this FastAPI app handles /api/*.
Locally:  uvicorn app.main:app --reload   then open http://127.0.0.1:8000
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from ramp import ai_render
from ramp.export import export_all, prepare
from ramp.geometry import DesignError
from ramp.layout import DOGS, bed_parts, grid_info, room_warnings, suggest
from ramp.mesh import web_meshes
from ramp.params import RampParams

PUBLIC = Path(__file__).resolve().parent.parent / "public"
OUT = Path(tempfile.gettempdir()) / "ramp_exports"   # /tmp is the only writable folder on Vercel

app = FastAPI(title="Modular Dog Ramp Configurator")


@app.get("/api/schema")
def schema():
    return {"schema": RampParams.model_json_schema(), "defaults": RampParams().model_dump(), "dogs": list(DOGS),
            "ai_render": ai_render.configured()}


@app.post("/api/preview")
def preview(params: RampParams):
    try:
        design, parts, nesting, bom = prepare(params)
    except DesignError as e:
        return JSONResponse(status_code=400, content={"errors": e.errors})
    # blocks come in assembly coordinates: the page places them itself (grid editor), so moving a block
    # never needs a new preview
    screws = sum(f.qty for f in design.fasteners if "screw" in f.fastener.lower())
    return {
        "config_id": params.config_id(),
        "kpis": [{"value": v, "label": k} for v, k in design.kpis]
                + [{"value": f"{screws}", "label": "Screws"},
                   {"value": f"{nesting.sheets}", "label": f"Stock panels ({nesting.utilisation * 100:.0f}% used)"}],
        "warnings": design.warnings + room_warnings(params),
        "meshes": web_meshes(parts),
        "bed": web_meshes(bed_parts(params)) if params.show_bed else [],
        "grid": grid_info(params),
        "fasteners": [f.__dict__ for f in design.fasteners],
        "bom": [ln.__dict__ for ln in bom.lines],
        "summary": {k: str(v) for k, v in bom.summary.items()},
    }


class SuggestRequest(BaseModel):
    params: RampParams
    dog: str = "medium (10-25 kg)"
    max_slope: float | None = None


@app.post("/api/suggest")
def suggest_sizes(req: SuggestRequest):
    """Size calculator: block sizes for this bed and dog."""
    return suggest(req.params, req.dog, req.max_slope)


class RenderReference(BaseModel):
    image: str                # data: URL (PNG, JPEG or WebP), resized in the browser
    role: str = "other"       # room | style | material | other


class RenderRequest(BaseModel):
    params: RampParams
    image: str                # PNG screenshot of the viewer, base64 or a data: URL
    style: str = ""           # optional extra direction from the user
    references: list[RenderReference] = []   # optional reference photos (room, style, material, other)


@app.post("/api/render")
def render_photo(req: RenderRequest):
    """Photo-realistic render of the current view with Gemini (needs GEMINI_API_KEY on the server)."""
    try:
        return ai_render.render(req.image, req.params, req.style,
                                [r.model_dump() for r in req.references])
    except ai_render.RenderError as e:
        return JSONResponse(status_code=e.status, content={"error": e.message})


@app.post("/api/export")
def export(params: RampParams):
    try:
        res = export_all(params, OUT)
    except DesignError as e:
        raise HTTPException(status_code=400, detail=e.errors)
    return FileResponse(res.zip_path, media_type="application/zip", filename=res.zip_path.name)


# Local development only: on Vercel the CDN serves public/ itself.
if not os.environ.get("VERCEL") and PUBLIC.is_dir():
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=PUBLIC, html=True), name="public")
