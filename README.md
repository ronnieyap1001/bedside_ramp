# Bedside Dog Ramp: Parametric Design & Production Package

Change the ramp's parameters in a browser and get everything a supplier needs to quote and build it:

| Output | Files |
|---|---|
| 3D model | `3d/ramp_assembly.step` (opens in Rhino, Fusion, SolidWorks), `.stl`, `.glb` |
| Mechanical drawings | `drawings/drawing_set_A3.pdf`: general arrangement with dimensions (third-angle), isometric + exploded view with balloons, parts list and assembly sequence, one detail sheet per part with hole table, nesting layout. Also `assembly_A3.dxf`. |
| CNC cut files | `cnc/P*.dxf`: one 1:1 DXF per part, plus `nesting_sheet_NN.dxf` laid out on stock sheets |
| BOM | `bom/bom.xlsx` (BOM, Summary, Parameters tabs) and `bom/bom.csv` |
| Re-run record | `params.json`: the exact inputs, so any order can be regenerated |

The ordering platform is **not** built yet. The web app here is the internal design tool it will sit on.

## Quick start

```bash
pip install -r requirements.txt
```

```bash
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. Change any value; the 3D view, figures, warnings and BOM update live. **Export package (ZIP)** takes about 30 s, most of it rendering the PDF drawings.

Command line, without the UI:

```bash
python -m ramp export --params presets/default.json --out out
```

```bash
python -m ramp export --set width=400 height=550 window=left --out out
```

Tests (the full export test takes about 30 s):

```bash
python -m pytest -q
```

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
ramp/model3d.py    build123d (OpenCascade) solids → STEP / STL / GLB / web meshes
ramp/cnc.py        per-part DXF, sheet nesting (MaxRects)
ramp/bom.py        BOM lines, summary, CSV + XLSX
ramp/drawings.py   A3 drawing sheets (hidden-line projection, dimensions, title block) → DXF + PDF
ramp/export.py     runs everything, writes the folder + ZIP
app/main.py        FastAPI: /api/schema, /api/preview, /api/export
app/static/        configurator UI (Three.js viewer)
```

To add a parameter, add a `Field` in `params.py` (with `json_schema_extra` for the UI group/step/unit) and use it in `geometry.py`. The UI form builds itself from the schema.

## Known limitations / next steps
- **Nesting uses bounding boxes.** It is fine for quoting; the shop's CAM may nest tighter. The default ramp needs **2 sheets** of 2440 × 1220: the 1.5 m side panels leave no room beside them for the 1.4 m deck and floor. A single 200 mm-wide ramp uses only about 17% of that plywood. The real saving comes from nesting several orders together (a natural feature for the ordering platform), or from buying cut-to-size/half sheets.
- **Deck nose.** The square-cut deck nose leaves a step of about 18 mm at the floor, covered by the carpet wrap. A bevelled nose needs a 5-axis or V-bit operation.
- **Ordering platform (future).** It wraps `/api/preview` in a customer-facing UI with a restricted parameter set, adds pricing (prices are already parameters), and calls `export_all` when an order is placed.
