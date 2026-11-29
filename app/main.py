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

from ramp.export import export_all, prepare
from ramp.geometry import DesignError
from ramp.mesh import web_meshes
from ramp.params import RampParams

PUBLIC = Path(__file__).resolve().parent.parent / "public"
OUT = Path(tempfile.gettempdir()) / "ramp_exports"   # /tmp is the only writable folder on Vercel

app = FastAPI(title="Bedside Ramp Configurator")


@app.get("/api/schema")
def schema():
    return {"schema": RampParams.model_json_schema(), "defaults": RampParams().model_dump()}


@app.post("/api/preview")
def preview(params: RampParams):
    try:
        design, parts, nesting, bom = prepare(params)
    except DesignError as e:
        return JSONResponse(status_code=400, content={"errors": e.errors})
    d = design.derived
    return {
        "config_id": params.config_id(),
        "derived": {
            "angle_deg": round(d.angle_deg, 2),
            "walkway": round(d.inner_width, 1),
            "deck_length": round(d.deck_length, 1),
            "finished_height": d.finished_height,
            "sheets": nesting.sheets,
            "utilisation": round(nesting.utilisation * 100),
            "screws": design.screw_count,
            "cleats": design.cleat_count,
        },
        "warnings": d.warnings,
        "meshes": web_meshes(parts),
        "bom": [ln.__dict__ for ln in bom.lines],
        "summary": {k: str(v) for k, v in bom.summary.items()},
    }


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
