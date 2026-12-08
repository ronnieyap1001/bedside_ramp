# Modular Dog Ramp: Parametric Design & Production Package

A dog ramp made of **3 light wooden cabinet blocks**: a front wedge, a rear box, and a top wedge that stacks on the box. The walking surface is anti-slip ribbed carpet. Change the ramp's parameters in a browser and get everything a supplier needs to quote and build it.

**Live tool: https://bedside-ramp.vercel.app** (works on any computer or tablet; nothing to install)

## How to use it (no installing anything)

1. **Open https://bedside-ramp.vercel.app** in any browser (Mac, Windows, iPad).
2. **Size it with the calculator.** Under *Arrangement* choose how the ramp stands next to the bed (end-on, alongside, or an L), at the bed's side or foot end, and which side; under *Bed (preview)* enter the mattress height and bed size. In the **Size calculator** card pick the dog's size and press *Suggest sizes*: it gives the block heights, lengths, both top flats, the overall length and whether it fits along the bed. *Apply to the ramp* fills them in.
   Then fine-tune the numbers on the left: block lengths, flat tops (0 = triangle), width, wood and the three board thicknesses, carpet, hand-holds, cabinet openings, screws…
   The 3D model, the key figures (both slopes, walkway width, box interior, weight of each block, stock panels needed) and the parts list update by themselves.
   - A **yellow note** is advice (for example "walkway is narrow").
   - A **red note** means the design can't be made (for example "too steep"); the Export button is greyed out until you fix it.
3. Drag the 3D model with the mouse to turn it; the **Exploded** button pulls the parts apart.
4. Click **Export package (ZIP)** and wait about 20–30 seconds. A ZIP file downloads.
5. Double-click the ZIP to unpack it. Inside:

| Folder | What it is | Who it's for |
|---|---|---|
| `drawings/drawing_set_A3.pdf` | Full drawing set: overall views with dimensions, isometric and exploded views, parts list with assembly steps, fastener schedule and joint details, room layout beside the bed, every part with its dimensions (2 per page), panel layout | You and the supplier: check it, print it |
| `cnc/` | Cutting files (DXF), one per part plus the parts laid out on stock panels (grain kept along the length) | **The CNC supplier** |
| `bom/bom.xlsx` | Bill of materials: every panel by block (with its thickness), carpet pieces and m² to order, hook plates, pads, screws, staples, glue, finish, weights | You (ordering) and the supplier (quoting) |
| `3d/` | 3D model: `.3dm` (opens directly in **Rhino**), `.step` (any CAD program), `.stl`, `.glb`, plus `ramp_with_bed.glb` (arranged beside the sample bed) | Rhino review, renders |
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
- `app/main.py` is the FastAPI app (Vercel detects it automatically). It serves `/api/schema`, `/api/preview`, `/api/suggest`, `/api/render` and `/api/export`.
- `public/` holds the web page, which Vercel serves from its CDN.
- `vercel.json` allows exports up to 300 s and keeps tests/presets out of the function.
- `requirements.txt` holds only the light runtime libraries (~220 MB installed; Vercel's limit is 500 MB). The 3D engine is our own: every part is a flat profile extruded to thickness, so we write STEP, 3DM, STL and GLB ourselves. A full CAD kernel such as OpenCascade (~380 MB) is not needed.
- A Vercel response can be at most 4.5 MB; the export ZIP is about 2–3 MB, and a test checks it stays under 4 MB.
- Vercel has no system fonts; `drawings.ensure_fonts()` registers matplotlib's DejaVu fonts so drawing text renders.
- The project `bedside-ramp` deploys automatically from this repository's default branch on every push.

## The design

Default values: **bed height 600, lower blocks 300, width 400, front wedge 750 (flat 150), rear blocks 750 (flat 150)**. That gives 1500 × 400 overall and two slopes of about 26°. The default wood is edge-glued **Paulownia** (very light; the carpet protects the walking surface) with **15 mm sides, 12 mm walking boards and 9 mm for everything else**: about **3.3 kg per block**.

### Weight per block (default size)

| Wood | Sides / walking boards / other (mm) | A / B / C (kg) |
|---|---|---|
| Oak (previous default) | 18 / 18 / 18 | 11.6 / 13.7 / 11.4 |
| Oak | 15 / 12 / 9 | 7.8 / 8.2 / 7.7 |
| Rubberwood | 15 / 12 / 9 | 6.7 / 7.0 / 6.6 |
| Pine | 15 / 12 / 9 | 5.7 / 5.8 / 5.6 |
| Poplar plywood | 15 / 12 / 9 | 5.2 / 5.3 / 5.1 |
| Poplar plywood | 12 / 12 / 9 | 4.9 / 4.9 / 4.8 |
| **Paulownia (default)** | **15 / 12 / 9** | **3.4 / 3.3 / 3.3** |
| Paulownia | 12 / 9 / 6 | 2.7 / 2.4 / 2.6 |

Weights include the carpet (about 0.5 kg per wedge), pads and hook plates. Each thickness can be set from 9 mm (6 mm for the "other" panels) to 30 mm in 1 mm steps; the tool warns when walking boards get thin for the width, or solid side panels thinner than 12 mm.

```
                         top flat (C3)
                       ┌───────────┐  ← bed height (carpet on top)
          C top wedge ╱ ╱  opening  │
                     ╱ ╱__________▐_│  ← C on pads; stopper cleat on B's lid in C's slot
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
| **A** front wedge (floor) | side panels A1-R / A1-L (housings, opening or front hand-hold), slope board A2 (saw bevels), top flat A3, back A4 (hook-plate recesses, hand-hold), bottom A5 |
| **B** rear box (floor) | side panels B1-R / B1-L, lid B2, bottom B3, front B4 (hook-plate recesses, hand-hold), back B5 (hand-hold), stopper cleat B6 |
| **C** top wedge (on B) | side panels C1-R / C1-L, slope board C2, top flat C3, back C4 (hand-hold; runs down to the underside; bevelled top if triangle), bottom C5 (stops short of C4 to leave the stopper slot) |

- **Top flat = 0 makes a block a triangle** (front wedge and/or top wedge).
- **Three board thicknesses:** side panels (they carry the load and hold the housings), walking boards (slope boards and landings) and everything else (lid, bottoms, fronts, backs, cleat). Each part's thickness is on its cut file, in the BOM and in the parts list, and the nesting uses one stack of stock panels per thickness.
- **Joinery:** glued housings (dados, about a third of the side panel thickness, 5 mm in 15 mm sides), and by default **countersunk screws** through the side panels into the edge of every cross panel (3 or 3.5 mm by 30 mm, at most 150 mm apart, at least 2 per joint). The CNC drills the clearance holes; you countersink them on the outside. Switch the screws off for glue only. The slope boards get two saw bevels (toe level with the floor, top plumb), so the surfaces meet the floor and the landing without steps or gaps.
- **Anti-slip carpet:** one piece of ribbed needle-punch carpet per wedge, over the slope and the landing, between the side rails. Cut it 20 mm oversize, glue it down, staple the ends and trim flush. Ribs run across the slope. Set the walking surface to "none" for bare wood.
- **Feet and locking:** all three blocks stand on the same 3 mm anti-slip pads. C stands on B's lid; a small **stopper cleat** glued and screwed on the lid sits in a slot in C's underside (between C's bottom and its back panel, 1 mm clear all round), so C can't slide forwards, backwards or sideways; lift C straight up to take it off. A hooks onto B with 2 pairs of recessed hook plates (lower A to lock, lift to release).
- **Hand-holds:** a 110 × 32 slot (adjustable) near the top of every end panel (A back, B front and back, C back), and near the toe of each wedge in the side panel without a cabinet opening (on the side with the opening, the opening is the grip). They can be switched off.
- **Wood:** choose the species (including light Paulownia, Poplar and plywood). Grain runs along every part's length and is kept along the stock panel when nesting.

"Right" and "left" are as seen standing at the floor end facing the bed.

### Fasteners

Every fastener is in the 3D model, the BOM (one line per block and size) and the **fastener schedule** (web page, drawing sheet 3 and the BOM): side-panel screws into each cross panel, 4 screws per hook-plate half, 3 screws holding the stopper cleat, 12 foot pads, and the carpet staples. The default ramp uses about 120 screws.

### Arrangement next to the bed

| Arrangement | How it stands | Footprint (default sizes) |
|---|---|---|
| **Straight, end-on** | C's high end meets the bed; the dog walks straight on | 400 along the bed, 1500 into the room |
| **Straight, alongside** | The ramp runs parallel to the bed edge; the dog steps sideways onto the bed | 1500 along the bed, 400 into the room |
| **L** | B and C stand end-on to the bed; A stands beside B, parallel to the bed edge, its back against B's side panel and flush with B's front. The dog climbs A, steps across from A's landing onto C's toe and turns up C | A's length + W along the bed, B's length into the room |

*Ramp at the bed's* picks the edge: the long **side** of the bed, or the **foot** (front) end. At the side the low end (or A, in the L) points towards the foot and is kept back from it by *Gap to the foot of the bed* (300 mm default) so nobody kicks it walking round the bed corner; at the foot end the ramp is centred on it. *Bed (alongside) / A (in the L) on the* is seen standing at the low end facing up the ramp.

In the L, A's top flat must be at least as long as the ramp is wide. B's side panel that A stands against carries the hook-plate recesses and gets no cabinet opening; C's side panel on that side has no rail over the first W of the slope, so the dog can step across. A itself is the same part as in the straight arrangements.

The sample bed (base, mattress, duvet, pillows, headboard; size and colours adjustable) is for checking the fit only: it does not change the configuration ID or the parts. The web page warns if the top landing is more than 30 mm off the mattress top, or if the ramp is longer than the bed side.

### Size calculator

For the chosen dog size (small / medium / large: slope 20° / 22° / 24°, width 350 / 400 / 500, top landing 300 / 400 / 500 mm) it:
- sets the top landing so that, with pads and carpet, it is level with the mattress;
- splits the height equally between the lower blocks and C;
- works out each block's length from the slope plus its flat (top flat for standing before stepping onto the bed; the front flat is the mid landing, or the turning square in the L);
- gives the overall length (A + B), the length along the bed and how far it sticks into the room, and checks it against the bed edge it stands at (the side minus the foot gap, or the foot end). When it does not fit it suggests another arrangement, or the slope that would fit.

You can set the steepest slope yourself. "Apply to the ramp" copies the sizes into the form.

### Photo-real render (AI)

"Render photo" sends a screenshot of the current 3D view (without the floor grid) to Google Gemini's image model, which repaints it as an interior photo. The prompt keeps the camera, shapes and sizes and describes the wood species, finish, carpet and bed colours from the form; an optional box adds your own direction (light, floor, room). The result can be saved as a PNG. It is for presentation only: the drawings and 3D files stay the reference.

Setup (once):
1. Create an API key at Google AI Studio (aistudio.google.com → Get API key). Image generation needs billing on that Google Cloud project; each image costs a few US cents.
2. In Vercel: project `bedside-ramp` → Settings → Environment Variables → add `GEMINI_API_KEY` or `Google_Gemini` (Production and Preview), then redeploy.
3. Optional: `GEMINI_IMAGE_MODEL` picks another Gemini image model (default `gemini-2.5-flash-image`).

The key stays on the server (`ramp/ai_render.py` calls Gemini; the browser never sees it). Without a key the button explains what is missing. Nothing is stored.

### Rules and warnings built in
- **Errors** block export:
  - slope over 38°;
  - top flat between 0 and 3 board thicknesses;
  - upper or lower block under 150 mm;
  - L arrangement with a front top flat shorter than the ramp width;
  - a part longer than the stock panel.
- **Warnings** still allow export:
  - slope over 30°;
  - walkway under 300 mm;
  - box interior under 200 mm high;
  - opening or hand-hold too small to fit, so it is omitted;
  - walking boards thin for the width, solid side panels under 12 mm, side rails barely above the carpet.

## For the CNC shop: DXF layers

| Layer | Meaning |
|---|---|
| `CUT_OUTSIDE` | Through cut, cutter outside the line (part profile) |
| `CUT_INSIDE` | Through cut, cutter inside the line (cabinet openings and hand-hold slots; true arcs) |
| `DRILL_3.5MM`, `DRILL_4MM` | Through clearance holes for the housing screws (side panels); countersink on the outer face |
| `POCKET_5MM`, `POCKET_2.5MM` | Pockets from the face shown: housings, hook-plate recesses |
| `BEVEL_NOCUT` | Where a saw bevel meets the face shown (secondary saw operation) |
| `GRAIN_NOCUT` | Grain direction (keep along the stock length) |
| `LABEL_NOCUT`, `SHEET_NOCUT` | Reference only |

Part DXFs are drawn **machining face up**, origin at the part's lower-left corner, grain along x, in mm. That is why the right and left side panels are mirror images.

## Code map

```
ramp/params.py     all parameters (ranges, defaults, UI groups) + derived values + design checks
ramp/geom2d.py     2D helpers: polygons, half-planes, offsets, bulge arcs, loops
ramp/geometry.py   the product: blocks A/B/C, every panel as solid + flat CNC part (single source of truth), fasteners
ramp/layout.py     arrangement next to the bed (block placement, L), sample bed, size calculator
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
ramp/ai_render.py  photo-real render of the 3D view with Gemini (key from GEMINI_API_KEY)
app/main.py        FastAPI: /api/schema, /api/preview, /api/suggest, /api/render, /api/export
public/            configurator web page (Three.js viewer)
```

To add a parameter, add a `Field` in `params.py` (with `json_schema_extra` for the UI group/step/unit) and use it in `geometry.py`. The UI form builds itself from the schema.

## Known limitations / next steps
- **Bevels are a saw operation.** The two bevels on each slope board (and on C's back panel when C is a triangle) are made on a saw after CNC cutting. They are marked on the cut files and drawings.
- **Nesting uses bounding boxes,** one stack per board thickness. It is good for quoting; the shop's CAM may nest tighter. The default ramp needs 3 stock panels of 2440 × 1220 (one each of 15, 12 and 9 mm), mostly part-used; setting all three thicknesses the same cuts that to 2. Nesting several orders together is the main saving.
- **Carpet** is bought by the m² (the BOM gives each piece and the total). Check the supplier's thickness and weight per m² and enter them, so the weights and heights are right.
- **Hook plates** are standard interlocking flush-mount panel connectors (about 60 × 40 mm a pair). Check the exact model with the supplier and adjust the recess if theirs differs.
- **Ordering platform (future).** It wraps `/api/preview` in a customer-facing UI with a restricted parameter set, adds pricing (prices are already parameters), and calls `export_all` when an order is placed.
