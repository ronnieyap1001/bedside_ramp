# Modular Dog Ramp: Parametric Design & Production Package

A dog ramp made of **3 solid-wood cabinet blocks**: a front wedge, a rear box, and a top wedge that stacks on the box. Change the sizes in a browser and get everything a supplier needs to quote and build it. Change the ramp's parameters in a browser and get everything a supplier needs to quote and build it.

**Live tool: https://bedside-ramp.vercel.app** (works on any computer or tablet; nothing to install)

## How to use it (no installing anything)

1. **Open https://bedside-ramp.vercel.app** in any browser (Mac, Windows, iPad).
2. **Change the numbers** on the left: bed height, block lengths, the flat tops (0 = triangle), width, wood species and board thickness, anti-slip tread, cabinet openings…
   The 3D model, the key figures (both slopes, walkway width, box interior, weight of each block, stock panels needed) and the parts list update by themselves.
   - A **yellow note** is advice (for example "walkway is narrow").
   - A **red note** means the design can't be made (for example "too steep"); the Export button is greyed out until you fix it.
3. Drag the 3D model with the mouse to turn it; the **Exploded** button pulls the parts apart.
4. Click **Export package (ZIP)** and wait about 20–30 seconds. A ZIP file downloads.
5. Double-click the ZIP to unpack it. Inside:

| Folder | What it is | Who it's for |
|---|---|---|
| `drawings/drawing_set_A3.pdf` | Full drawing set: overall views with dimensions, isometric and exploded views, parts list with assembly steps and joint details, every part with its dimensions (2 per page), panel layout | You and the supplier: check it, print it |
| `cnc/` | Cutting files (DXF), one per part plus the parts laid out on stock panels (grain kept along the length) | **The CNC supplier** |
| `bom/bom.xlsx` | Bill of materials: every panel by block, pins, hook plates, pads, rubber strips, glue, finish, weights, timber schedule | You (ordering) and the supplier (quoting) |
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

Default values: **bed height 600, lower blocks 300, width 400, front wedge 750 (flat 150), rear blocks 750 (flat 150)**. That gives 1500 × 400 overall and two slopes of 26.3°. The material is 18 mm edge-glued solid oak.

```
                         top flat (C3)
                       ┌───────────┐  ← bed height
          C top wedge ╱ ╱  opening  │
                     ╱ ╱____________│  ← 4 pins (B lid) into C's base
   A front wedge    │      B        │
  flat (A3) ┌──────┐│  rear box     │
          ╱ ╱  open ││  (dog den /  │
   slope ╱ ╱  -ing  ││   storage)   │
        ╱ ╱_________││______________│
       0 ── A ──────┴──── B / C ─────  length
        hook plates join A's back to B's front
```

| Block | Panels (codes) |
|---|---|
| **A** front wedge (floor) | side panels A1-R / A1-L (housings, opening), slope board A2 (tread, saw bevels), top flat A3, back A4 (hook-plate recesses), bottom A5 |
| **B** rear box (floor) | side panels B1-R / B1-L, lid B2 (4 blind pin holes), bottom B3, front B4 (hook-plate recesses), back B5 |
| **C** top wedge (on B) | side panels C1-R / C1-L, slope board C2, top flat C3, back C4 (bevelled top if triangle), base C5 (4 through holes) |

- **Top flat = 0 makes a block a triangle** (front wedge and/or top wedge).
- **Joinery:** glued housings (dados, about a third of the board thickness, 6 mm in 18 mm boards); no visible screws. The slope boards get two saw bevels (toe level with the floor, top plumb), so the surfaces meet the floor and the landing without steps or gaps.
- **Anti-slip tread:** rubber strips glued into routed grooves (default), plain grooves, glued-on wooden cleats, or none. Grooves run the full width and their ends hide in the side housings.
- **Locking:** C sits on 4 hardwood pins in B's lid. A hooks onto B with 2 pairs of recessed hook plates (lower A to lock, lift to release). A and B stand on 3 mm anti-slip pads.
- **Timber sizes are generalised:** choose the species and one standard board thickness (15/18/20/22/26 mm). Housing depth, pin size and hole sizes follow from it. Grain runs along every part's length and is kept along the stock panel when nesting.

"Right" and "left" are as seen standing at the floor end facing the bed.

### Rules and warnings built in
- **Errors** block export:
  - slope over 38°;
  - top flat between 0 and 3 board thicknesses;
  - upper or lower block under 150 mm;
  - grooves too deep (over 1/4 of the board) or wider than their spacing;
  - a part longer than the stock panel.
- **Warnings** still allow export:
  - slope over 30°;
  - walkway under 300 mm;
  - box interior under 200 mm high;
  - opening too small to fit, so it is omitted.

## For the CNC shop: DXF layers

| Layer | Meaning |
|---|---|
| `CUT_OUTSIDE` | Through cut, cutter outside the line (part profile) |
| `CUT_INSIDE` | Through cut, cutter inside the line (cabinet opening; true arcs) |
| `POCKET_6MM`, `POCKET_3MM`, `POCKET_2.5MM` | Pockets from the face shown: housings, tread grooves (open at both edges), hook-plate recesses |
| `DRILL_10.2MM_14DEEP` / `DRILL_10.5MM` | Blind pin holes (box lid) / through holes (top wedge base) |
| `BEVEL_NOCUT` | Where a saw bevel meets the face shown (secondary saw operation) |
| `GRAIN_NOCUT` | Grain direction (keep along the stock length) |
| `LABEL_NOCUT`, `SHEET_NOCUT` | Reference only |

Part DXFs are drawn **machining face up**, origin at the part's lower-left corner, grain along x, in mm. That is why the right and left side panels are mirror images.

## Code map

```
ramp/params.py     all parameters (ranges, defaults, UI groups) + derived values + design checks
ramp/geom2d.py     2D helpers: polygons, half-planes, offsets, bulge arcs, loops
ramp/geometry.py   the product: blocks A/B/C, every panel as solid + flat CNC part (single source of truth)
ramp/solids.py     prism engine: Frame (XZ / XY / YZ), layered panels with pockets on either face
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
- **Bevels are a saw operation.** The two bevels on each slope board (and on C's back panel when C is a triangle) are made on a saw after CNC cutting. They are marked on the cut files and drawings.
- **Nesting uses bounding boxes.** It is good for quoting; the shop's CAM may nest tighter. The default ramp needs 2 stock panels of 2440 × 1220 (about 48% used). Nesting several orders together is the main saving.
- **Hook plates** are standard interlocking flush-mount panel connectors (about 60 × 40 mm a pair). Check the exact model with the supplier and adjust the recess if theirs differs.
- **Ordering platform (future).** It wraps `/api/preview` in a customer-facing UI with a restricted parameter set, adds pricing (prices are already parameters), and calls `export_all` when an order is placed.
