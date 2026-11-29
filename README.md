# Bedside Dog Ramp: Parametric Design & Production Package

Change the ramp's parameters in a browser and get everything a supplier needs to quote and build it.

**Live tool: https://bedside-ramp.vercel.app** (works on any computer or tablet; nothing to install)

## How to use it (no installing anything)

1. **Open https://bedside-ramp.vercel.app** in any browser (Mac, Windows, iPad).
2. **Change the numbers** on the left: length, height, width, plywood thickness, window, cleats…
   The 3D model, the key figures (slope, walkway width, sheets needed) and the parts list update by themselves.
   - A **yellow note** is advice (for example "walkway is narrow").
   - A **red note** means the design can't be made (for example "too steep"); the Export button is greyed out until you fix it.
3. Drag the 3D model with the mouse to turn it; the **Exploded** button pulls the parts apart.
4. Click **Export package (ZIP)** and wait about 20–30 seconds. A ZIP file downloads.
5. Double-click the ZIP to unpack it. Inside:

| Folder | What it is | Who it's for |
|---|---|---|
| `drawings/drawing_set_A3.pdf` | Full drawing set: overall views with dimensions, exploded view with parts list and assembly steps, one page per part with hole positions, sheet layout | You and the supplier: check it, print it |
| `cnc/` | Cutting files (DXF), one per part plus the parts laid out on plywood sheets | **The CNC supplier** |
| `bom/bom.xlsx` | Bill of materials: every part, size, quantity, screws, carpet, glue | You (ordering) and the supplier (quoting) |
| `3d/` | 3D model: `.3dm` (opens directly in **Rhino**), `.step` (any CAD program), `.stl`, `.glb` | Rhino review, renders |
| `params.json` | The exact settings, so the same ramp can be made again later | Keep with the order |

**To send to your supplier:** the `cnc/` folder, `drawing_set_A3.pdf` and `bom.xlsx`.

Tip: **Save params** downloads your current settings; **Load params** brings them back later.

## For developers

Run it on your own computer:

```bash
pip install -r requirements-dev.txt
```

```bash
uvicorn app.main:app --reload
```

Then open http://127.0.0.1:8000. Command line, without the web page:

```bash
python -m ramp export --params presets/default.json --out out
```

Tests (`build123d` from `requirements-dev.txt` is only used to double-check the STEP file in OpenCascade):

```bash
python -m pytest -q
```

### Deployment (Vercel)
- `app/main.py` is the FastAPI app (Vercel detects it automatically). It serves `/api/schema`, `/api/preview` and `/api/export`.
- `public/` holds the web page, which Vercel serves from its CDN.
- `vercel.json` allows exports up to 300 s and keeps tests/presets out of the function.
- `requirements.txt` holds only the light runtime libraries (~220 MB installed; Vercel's limit is 500 MB). The 3D engine is our own: every part is a flat profile extruded to thickness, so we write STEP, 3DM, STL and GLB ourselves. A full CAD kernel such as OpenCascade (~380 MB) is not needed.
- A Vercel response can be at most 4.5 MB; the export ZIP is about 2–3 MB, and a test checks it stays under 4 MB.
- Vercel has no system fonts; `drawings.ensure_fonts()` registers matplotlib's DejaVu fonts so drawing text renders.
- The project `bedside-ramp` deploys automatically from this repository's default branch on every push.

## The design

Default values follow the brief: **1500 long × 600 high × 200 wide, 20 mm plywood, CNC-cut flat pack**.

```
            landing (P3)
          ┌──────────┐ ← height (plywood top; carpet adds 6 mm)
        ╱ ╱          │
  deck ╱ ╱  window   │ back panel (P4)
 (P2) ╱ ╱  (cubby)   │
     ╱ ╱_____________│
    ╱__ cubby floor (P5)
   0 ─────────────── length
```

| Part | Notes |
|---|---|
| P1-R / P1-L side panels | Mirror images. Dado pockets on the inner face house every cross panel. CNC-drilled pilot holes for 4×40 countersunk screws. Optional window (`both`/`left`/`right`/`none`). |
| P2 deck | Square-cut rectangle. The lower end sits on the floor and the upper end butts the landing. |
| P3 landing, P4 back, P5 cubby floor | Rectangles housed in the dados. |
| C1 cleats | Hardwood/pine strips screwed over the carpet at `cleat_spacing`. |
| CP1 carpet | One piece over deck and landing, wrapped over the floor nose. |

"Right" and "left" are as seen standing at the floor end facing the bed.

### Rules and warnings built in
- **Errors** block export: slope over 35°, dado deeper than 60% of the sheet, clear width under 80 mm, landing too short.
- **Warnings** still allow export: slope over 28°, walkway under 300 mm (small dogs only), cleats too close, window too small to fit.
- The overall length is exact. Because the deck's nose is square-cut (3-axis CNC can't bevel), the slope angle is solved so the footprint is still exactly `length`.

## For the CNC shop: DXF layers

| Layer | Meaning |
|---|---|
| `CUT_OUTSIDE` | Through cut, cutter outside the line (part profile) |
| `CUT_INSIDE` | Through cut, cutter inside the line (window; true arcs) |
| `POCKET_6MM` | Pocket 6 mm deep from the top face (dados; depth follows `dado_depth`) |
| `DRILL_4MM` | Through holes; countersink later from the outer face |
| `LABEL_NOCUT`, `SHEET_NOCUT` | Reference only |

Part DXFs are drawn **pocket face up**, origin at the part's lower-left corner, in mm. That is why the two side panels are mirror images.

## Code map

```
ramp/params.py     all parameters (ranges, defaults, UI groups) + derived values + design checks
ramp/geometry.py   pure 2D geometry, the single source of truth
ramp/solids.py     parts as prisms (2D region × thickness); side panels = 2 layers (dados)
ramp/mesh.py       triangle meshes, STL + GLB writers, web viewer meshes
ramp/step_writer.py exact STEP AP214 (planes + cylinders), coloured, named per part
ramp/rhino.py      native Rhino .3dm (extrusions with exact arcs, layers per material)
ramp/hlr.py        hidden-line projection for the drawings (depth buffer)
ramp/model3d.py    3D export entry point
ramp/cnc.py        per-part DXF, sheet nesting (MaxRects)
ramp/bom.py        BOM lines, summary, CSV + XLSX
ramp/drawings.py   A3 drawing sheets (hidden-line projection, dimensions, title block) → DXF + PDF
ramp/export.py     runs everything, writes the folder + ZIP
app/main.py        FastAPI: /api/schema, /api/preview, /api/export
public/            configurator web page (Three.js viewer)
```

To add a parameter, add a `Field` in `params.py` (with `json_schema_extra` for the UI group/step/unit) and use it in `geometry.py`. The UI form builds itself from the schema.

## Known limitations / next steps
- **Nesting uses bounding boxes.** It is fine for quoting; the shop's CAM may nest tighter. The default ramp needs **2 sheets** of 2440 × 1220: the 1.5 m side panels leave no room beside them for the 1.4 m deck and floor. A single 200 mm-wide ramp uses only about 17% of that plywood. The real saving comes from nesting several orders together (a natural feature for the ordering platform), or from buying cut-to-size/half sheets.
- **Deck nose.** The square-cut deck nose leaves a step of about 18 mm at the floor, covered by the carpet wrap. A bevelled nose needs a 5-axis or V-bit operation.
- **Ordering platform (future).** It wraps `/api/preview` in a customer-facing UI with a restricted parameter set, adds pricing (prices are already parameters), and calls `export_all` when an order is placed.
