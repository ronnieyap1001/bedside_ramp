import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

const $ = (s) => document.querySelector(s);
let schema, defaults, params = {};
let previewTimer = null, previewSeq = 0;

// ---------------------------------------------------------------- form
async function init() {
  const res = await fetch("/api/schema");
  const data = await res.json();
  schema = data.schema;
  defaults = data.defaults;
  if (!data.ai_render) $("#ai-note").textContent = "Not set up yet: needs a GEMINI_API_KEY in the server settings.";
  setupAi(data.ai_options);
  $("#calc-dog").innerHTML = data.dogs.map((d, i) => `<option ${i === 1 ? "selected" : ""}>${d}</option>`).join("");
  params = { ...defaults };
  try {
    const saved = JSON.parse(localStorage.getItem("ramp-params") || "null");
    if (saved) params = { ...defaults, ...saved };
  } catch { /* storage unavailable */ }
  buildForm();
  initViewer();
  schedulePreview(0);
}

function buildForm() {
  const form = $("#form");
  form.innerHTML = "";
  const groups = {};
  for (const [key, prop] of Object.entries(schema.properties)) {
    if (prop.hidden) continue;                 // e.g. the block placement: set on the grid in the 3D view
    const g = prop.group || "Other";
    (groups[g] ||= []).push([key, prop]);
  }
  let first = true;
  for (const [g, fields] of Object.entries(groups)) {
    const det = document.createElement("details");
    det.className = "group";
    det.open = first || g === "Blocks" || g === "Bed (preview)";
    first = false;
    det.innerHTML = `<summary>${g}</summary>`;
    for (const [key, prop] of fields) det.appendChild(fieldFor(key, prop));
    form.appendChild(det);
  }
}

function fieldFor(key, prop) {
  const wrap = document.createElement("div");
  wrap.className = "field";
  const label = prop.label || prop.title || key;
  const unit = prop.unit ? `<span class="unit">${prop.unit}</span>` : "";
  const id = `f-${key}`;
  const value = params[key];

  if (prop.type === "boolean") {
    wrap.classList.add("check");
    wrap.innerHTML = `<label for="${id}"><input id="${id}" type="checkbox" ${value ? "checked" : ""}> ${label}</label>`;
    wrap.querySelector("input").addEventListener("change", (e) => set(key, e.target.checked));
  } else if (prop.enum) {
    wrap.innerHTML = `<label for="${id}">${label}</label><select id="${id}">${prop.enum
      .map((o) => `<option ${o === value ? "selected" : ""}>${o}</option>`).join("")}</select>`;
    const numeric = prop.enum.every((o) => typeof o === "number");
    wrap.querySelector("select").addEventListener("change", (e) => set(key, numeric ? +e.target.value : e.target.value));
  } else if (prop.widget === "color") {
    wrap.innerHTML = `<label for="${id}">${label}</label><input id="${id}" type="color" value="${escapeAttr(value)}">`;
    wrap.querySelector("input").addEventListener("input", (e) => set(key, e.target.value));
  } else if (prop.type === "string") {
    wrap.innerHTML = `<label for="${id}">${label}</label><input id="${id}" type="text" value="${escapeAttr(value)}">`;
    wrap.querySelector("input").addEventListener("change", (e) => set(key, e.target.value));
  } else {
    const min = prop.minimum ?? 0, max = prop.maximum, step = prop.step ?? 1;
    const slider = max !== undefined
      ? `<input type="range" min="${min}" max="${max}" step="${step}" value="${value}" aria-label="${label}">` : "<span></span>";
    wrap.innerHTML = `<label for="${id}">${label} ${unit}</label>
      <div class="row">${slider}<input id="${id}" type="number" min="${min}" ${max !== undefined ? `max="${max}"` : ""} step="${step}" value="${value}"></div>`;
    const range = wrap.querySelector('input[type="range"]');
    const num = wrap.querySelector('input[type="number"]');
    range?.addEventListener("input", (e) => { num.value = e.target.value; set(key, +e.target.value); });
    num.addEventListener("change", (e) => {
      let v = +e.target.value;
      if (Number.isNaN(v)) v = defaults[key];
      v = Math.max(min, max !== undefined ? Math.min(max, v) : v);
      num.value = v;
      if (range) range.value = v;
      set(key, v);
    });
  }
  if (prop.description) {
    const h = document.createElement("div");
    h.className = "hint";
    h.textContent = prop.description;
    wrap.appendChild(h);
  }
  return wrap;
}

function escapeAttr(s) { return String(s ?? "").replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;"); }

function set(key, value) {
  params[key] = value;
  try { localStorage.setItem("ramp-params", JSON.stringify(params)); } catch { /* ignore */ }
  schedulePreview();
}

// ---------------------------------------------------------------- preview
function schedulePreview(delay = 250) {
  clearTimeout(previewTimer);
  previewTimer = setTimeout(runPreview, delay);
}

async function runPreview() {
  const seq = ++previewSeq;
  $("#busy").hidden = false;
  try {
    const res = await fetch("/api/preview", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params),
    });
    const data = await res.json();
    if (seq !== previewSeq) return;
    if (!res.ok) {
      showMessages([], data.errors || (data.detail || []).map((d) => `${d.loc?.slice(-1)[0]}: ${d.msg}`));
      return;
    }
    $("#config-id").textContent = data.config_id;
    showMessages(data.warnings, []);
    showKpis(data.kpis);
    showBom(data.bom, data.summary);
    showFasteners(data.fasteners);
    showMeshes(data.meshes, data.bed, data.grid, data.config_id);
  } catch (err) {
    showMessages([], [`Preview failed: ${err.message}`]);
  } finally {
    if (seq === previewSeq) $("#busy").hidden = true;
  }
}

function showMessages(warnings, errors) {
  const box = $("#messages");
  box.innerHTML = "";
  for (const e of errors) box.insertAdjacentHTML("beforeend", `<div class="msg err">${e}</div>`);
  for (const w of warnings) box.insertAdjacentHTML("beforeend", `<div class="msg warn">${w}</div>`);
  $("#export").disabled = errors.length > 0;
}

function showKpis(kpis) {
  $("#kpis").innerHTML = kpis.map(({ value, label }) =>
    `<div class="kpi"><div class="v">${value}</div><div class="k">${label}</div></div>`).join("");
}

function showBom(lines, summary) {
  const fmt = (v) => (v === null || v === undefined ? "" : v);
  $("#bom tbody").innerHTML = lines.map((l) => `<tr>
      <td>${l.item}</td><td>${l.part_no}</td><td>${l.description}</td><td>${l.material}</td><td>${l.spec}</td>
      <td class="num">${fmt(l.length)}</td><td class="num">${fmt(l.width)}</td><td class="num">${l.qty}</td>
      <td>${l.total}</td><td class="ops">${l.operations}</td></tr>`).join("");
  $("#bom-note").textContent = `${summary["Timber"]} · panel area ${summary["Panel area (m², one face)"]} m² · ` +
    `${summary["Stock panels"]} · cost ${summary["Material cost estimate"]}`;
}

function showFasteners(list) {
  $("#fasteners tbody").innerHTML = list.map((f) => `<tr><td>${f.block}</td><td>${f.joint}</td><td>${f.fastener}</td>
      <td>${f.size}</td><td class="num">${f.qty}</td><td class="ops">${f.notes}</td></tr>`).join("");
  const screws = list.filter((f) => /screw/i.test(f.fastener)).reduce((a, f) => a + f.qty, 0);
  $("#fast-note").textContent = `${screws} screws in total`;
}

// ---------------------------------------------------------------- size calculator
let suggestion = null;
$("#calc-run").addEventListener("click", async () => {
  const slope = parseFloat($("#calc-slope").value);
  const res = await fetch("/api/suggest", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ params, dog: $("#calc-dog").value, max_slope: Number.isFinite(slope) ? slope : null }),
  });
  const data = await res.json();
  if (!res.ok) { $("#calc-out").textContent = "Could not calculate: check the inputs."; return; }
  suggestion = data.params;
  const s = data.params;
  const rows = [
    ["Height to the top landing (wood)", `${s.height} mm`, `${data.finished_height} mm with pads and carpet`],
    ["Lower blocks A and B height", `${s.lower_height} mm`, ""],
    ["Width", `${s.width} mm`, ""],
    ["Front wedge A length / top flat", `${s.front_length} / ${s.front_flat} mm`, `slope ${data.slopes[0]}°`],
    ["Rear blocks B + C length / top flat", `${s.rear_length} / ${s.top_flat} mm`, `slope ${data.slopes[1]}°`],
    ["Overall ramp length (A + B)", `${data.overall_length} mm`, "straight, A against B"],
  ];
  $("#calc-out").classList.remove("muted");
  $("#calc-out").innerHTML = `<table class="calc-table">${rows.map((r) =>
      `<tr><th>${r[0]}</th><td>${r[1]}</td><td class="muted">${r[2]}</td></tr>`).join("")}</table>
    <ul>${data.notes.map((n) => `<li>${n}</li>`).join("")}${data.errors.map((e) => `<li class="err-ink">${e}</li>`).join("")}</ul>`;
  $("#calc-apply").disabled = data.errors.length > 0;
});
$("#calc-apply").addEventListener("click", () => {
  if (!suggestion) return;
  Object.assign(params, suggestion);
  params.placement = null;                    // back to the default place for the new sizes
  try { localStorage.setItem("ramp-params", JSON.stringify(params)); } catch { /* ignore */ }
  buildForm();
  schedulePreview(0);
  toast("Calculator sizes applied");
});

// ---------------------------------------------------------------- 3D viewer
// The server sends the blocks in assembly coordinates. They sit in two unit groups, A and B + C (C rides
// on B), that the grid editor moves and turns on the client: moving a block never asks the server again.
let renderer, scene, camera, controls, helpers, explodeT = 0, explodeTarget = 0;
const units = {};                    // "A" | "BC" -> THREE.Group
const outlines = {};                 // footprint outline per unit (on the floor)
let bedGroup, gridInfo = null, place = null, selected = null, meshKey = "", bedKey = "";
const UNIT_OF = { A: "A", B: "BC", C: "BC" };
const UNIT_NAME = { A: "A", BC: "B + C" };

function initViewer() {
  const host = $("#viewer");
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setClearColor(0x000000, 0);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  host.appendChild(renderer.domElement);
  scene = new THREE.Scene();
  camera = new THREE.PerspectiveCamera(35, 1, 10, 50000);
  camera.up.set(0, 0, 1);
  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8070, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(-1500, -2500, 3000);
  scene.add(sun);
  helpers = new THREE.Group();                 // grid + outlines: hidden for the AI photo
  scene.add(helpers);
  const fine = new THREE.GridHelper(8000, 160, 0xc9c3b9, 0xd9d4cc);   // 50 mm cells
  const coarse = new THREE.GridHelper(8000, 16, 0xa39c90, 0xa39c90);  // 500 mm
  for (const [g, o] of [[fine, 0.35], [coarse, 0.6]]) {
    g.rotation.x = Math.PI / 2;
    g.position.set(-1000, 1000, 0);
    g.material.transparent = true;
    g.material.opacity = o;
    g.material.depthWrite = false;
    helpers.add(g);
  }
  coarse.position.z = 0.5;
  for (const u of ["A", "BC"]) {
    units[u] = new THREE.Group();
    scene.add(units[u]);
    const geo = new THREE.BufferGeometry().setFromPoints([0, 1, 2, 3].map(() => new THREE.Vector3()));
    outlines[u] = new THREE.LineLoop(geo, new THREE.LineBasicMaterial({ color: 0x8a8378 }));
    helpers.add(outlines[u]);
  }
  bedGroup = new THREE.Group();
  scene.add(bedGroup);
  new ResizeObserver(resize).observe(host);
  resize();
  setView("iso");
  initGridEditor();
  (function loop() {
    requestAnimationFrame(loop);
    if (Math.abs(explodeT - explodeTarget) > 1e-3) {
      explodeT += (explodeTarget - explodeT) * 0.15;
      applyExplode();
    }
    controls.update();
    renderer.render(scene, camera);
  })();
}

function resize() {
  const host = $("#viewer");
  const w = host.clientWidth, h = host.clientHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}

function clearGroup(g) {
  for (const c of [...g.children]) {
    c.traverse((o) => { o.geometry?.dispose(); o.material?.dispose?.(); });
    g.remove(c);
  }
}

function buildMesh(m) {
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(m.positions, 3));
  geo.setIndex(m.indices);
  geo.computeVertexNormals();
  const bed = m.material === "bed";
  const mat = new THREE.MeshStandardMaterial({ color: m.color, roughness: m.material === "carpet" || bed ? 0.95 : 0.7,
    metalness: ["screw", "steel"].includes(m.material) ? 0.6 : 0, flatShading: true });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.userData = { explode: new THREE.Vector3(...m.explode), code: m.code, bed };
  if (!["screw", "bed"].includes(m.material)) {
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 25),
      new THREE.LineBasicMaterial({ color: 0x3a3530, transparent: true, opacity: 0.45 }));
    mesh.add(edges);
  }
  return mesh;
}

function showMeshes(meshes, bed, grid, configId) {
  gridInfo = grid;
  // the same configuration gives the same parts: keep the meshes (only the bed or placement changed)
  if (configId !== meshKey) {
    meshKey = configId;
    for (const u of Object.keys(units)) clearGroup(units[u]);
    for (const m of meshes) units[UNIT_OF[m.block] || "BC"].add(buildMesh(m));
  }
  const bk = JSON.stringify(bed.map((m) => [m.code, m.color, m.positions.length, m.positions[0], m.positions[1], m.positions[2]]));
  if (bk !== bedKey) {
    bedKey = bk;
    clearGroup(bedGroup);
    for (const m of bed) bedGroup.add(buildMesh(m));
  }
  if (!params.placement || !place) place = structuredClone(grid.placement);
  for (const u of Object.keys(units)) applyPlacement(u);
  applyExplode();
  paintUnits();
  if (!showMeshes.fitted) { fit(); showMeshes.fitted = true; }
}

function applyExplode() {
  for (const g of Object.values(units)) for (const m of g.children) m.position.copy(m.userData.explode).multiplyScalar(explodeT);
}

function bounds(withBed = false) {
  const box = new THREE.Box3();
  for (const g of Object.values(units)) box.expandByObject(g);
  if (withBed) box.expandByObject(bedGroup);
  return box.isEmpty() ? new THREE.Box3(new THREE.Vector3(-1500, 300, 0), new THREE.Vector3(0, 700, 600)) : box;
}

function setView(kind) {
  const box = bounds(kind === "plan"), c = box.getCenter(new THREE.Vector3()), size = box.getSize(new THREE.Vector3()).length();
  const dir = kind === "side" ? new THREE.Vector3(0, -1, 0.02)
    : kind === "plan" ? new THREE.Vector3(0.001, -0.02, 1) : new THREE.Vector3(-0.9, -1.3, 0.8);
  const k = kind === "plan" ? 1.5 : (params.show_bed ? 1.9 : 1.35);
  camera.position.copy(c).add(dir.normalize().multiplyScalar(size * k));
  controls.target.copy(c);
  controls.update();
}

function fit() { setView("iso"); }

// ---------------------------------------------------------------- grid editor
// A unit's placement is [x, y, turn]: (x, y) = the corner of its turned footprint nearest the origin, turn in
// 90° steps. Moves go in whole grid steps; an edge that lands within half a step of another unit's edge or the
// bed's snaps flush to it, so blocks can stand tight together whatever their sizes.

const cosd = (t) => Math.round(Math.cos(t * Math.PI / 180));
const sind = (t) => Math.round(Math.sin(t * Math.PI / 180));
const rot = (t, x, y) => [cosd(t) * x - sind(t) * y, sind(t) * x + cosd(t) * y];

function turnedBox(u, t) {
  const [x0, y0, x1, y1] = gridInfo.units[u];
  const pts = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(([x, y]) => rot(t, x, y));
  return [Math.min(...pts.map((p) => p[0])), Math.min(...pts.map((p) => p[1])),
          Math.max(...pts.map((p) => p[0])), Math.max(...pts.map((p) => p[1]))];
}

function footprint(u, pl = place[u]) {
  const [lx0, ly0, lx1, ly1] = turnedBox(u, pl[2]);
  return [pl[0], pl[1], pl[0] + lx1 - lx0, pl[1] + ly1 - ly0];
}

function toRoom(u, x, y) {                    // assembly point of unit u -> room (x, y)
  const [lx0, ly0] = turnedBox(u, place[u][2]);
  const [rx, ry] = rot(place[u][2], x, y);
  return [rx + place[u][0] - lx0, ry + place[u][1] - ly0];
}

function applyPlacement(u) {
  if (!gridInfo || !place) return;
  const [x, y, t] = place[u];
  const [lx0, ly0] = turnedBox(u, t);
  units[u].rotation.z = t * Math.PI / 180;
  units[u].position.set(x - lx0, y - ly0, 0);
  const [a, b, c, d] = footprint(u);
  const pos = outlines[u].geometry.attributes.position;
  [[a, b], [c, b], [c, d], [a, d]].forEach(([px, py], i) => pos.setXYZ(i, px, py, 1));
  pos.needsUpdate = true;
  outlines[u].geometry.computeBoundingSphere();
}

const overlaps = (a, b, tol = 1) => a[0] < b[2] - tol && b[0] < a[2] - tol && a[1] < b[3] - tol && b[1] < a[3] - tol;

function snap(u, pl) {
  const fp = footprint(u, pl), half = gridInfo.step / 2;
  const others = Object.keys(units).filter((o) => o !== u).map((o) => footprint(o));
  if (params.show_bed !== false) others.push(gridInfo.bed);
  for (const axis of [0, 1]) {
    let best = null;
    for (const o of others) for (const e of [o[axis], o[axis + 2]]) for (const c of [fp[axis], fp[axis + 2]]) {
      const dlt = e - c;
      if (Math.abs(dlt) < half && (best === null || Math.abs(dlt) < Math.abs(best))) best = dlt;
    }
    if (best) pl[axis] += best;
  }
  pl[0] = Math.round(pl[0]); pl[1] = Math.round(pl[1]);
  return pl;
}

function check() {
  const issues = [], notes = [];
  const fa = footprint("A"), fb = footprint("BC"), bed = gridInfo.bed;
  const bad = new Set();
  if (overlaps(fa, fb)) { issues.push("A and B + C overlap"); bad.add("A").add("BC"); }
  for (const [u, f] of [["A", fa], ["BC", fb]]) {
    if (params.show_bed !== false && overlaps(f, bed)) { issues.push(`${UNIT_NAME[u]} overlaps the bed`); bad.add(u); }
  }
  const [tx, ty] = toRoom("BC", ...gridInfo.top_end);
  const gap = Math.hypot(Math.max(bed[0] - tx, 0, tx - bed[2]), Math.max(bed[1] - ty, 0, ty - bed[3]));
  if (gap > 30) issues.push(`C's top landing is ${Math.round(gap)} mm from the bed`);
  const ha = toRoom("A", ...gridInfo.hook), hb = toRoom("BC", ...gridInfo.hook);
  if (gridInfo.hook_plates && (Math.hypot(ha[0] - hb[0], ha[1] - hb[1]) > 1 || place.A[2] !== place.BC[2]))
    notes.push("A is not against B's front, so the hook plates don't lock it");
  return { issues, notes, bad };
}

function paintUnits(plain = false) {
  if (!gridInfo || !place) return;
  const { issues, notes, bad } = check();
  for (const [u, g] of Object.entries(units)) {
    const hex = plain ? 0x000000 : bad.has(u) ? 0x8a1010 : u === selected ? 0x1d4fa0 : 0x000000;
    g.traverse((o) => { if (o.isMesh) { o.material.emissive.setHex(hex); o.material.emissiveIntensity = 0.45; } });
    outlines[u].material.color.setHex(bad.has(u) ? 0xd03030 : u === selected ? 0x2f6fd6 : 0x8a8378);
  }
  for (const b of document.querySelectorAll("#grid-tools [data-unit]"))
    b.setAttribute("aria-pressed", String(b.dataset.unit === selected));
  if (plain) return;
  const [x0, y0, x1, y1] = [0, 1, 2, 3].map((i) => (i < 2 ? Math.min : Math.max)(footprint("A")[i], footprint("BC")[i]));
  const sel = selected ? `${UNIT_NAME[selected]} at ${place[selected][0]}, ${place[selected][1]} mm, turned ${place[selected][2]}°. ` +
      "Drag it, or arrows / WASD (Shift ×5), Q / E to turn, Esc to let go. "
    : "Click a block (or press 1 / 2) to move it on the 50 mm grid. ";
  $("#grid-status").innerHTML = `${sel}Floor space ${x1 - x0} × ${y1 - y0} mm.` +
    issues.map((t) => ` <span class="bad">${t}.</span>`).join("") + notes.map((t) => ` <span class="note">${t}.</span>`).join("");
}

function commitPlacement() {
  params.placement = structuredClone(place);
  try { localStorage.setItem("ramp-params", JSON.stringify(params)); } catch { /* ignore */ }
  for (const u of Object.keys(units)) applyPlacement(u);
  paintUnits();
}

function select(u) {
  selected = u;
  paintUnits();
}

function moveSelected(dx, dy) {               // dx, dy in grid steps, relative to the screen
  if (!place) return;
  if (!selected) select("A");
  // screen "up" = the floor axis closest to where the camera looks
  const f = new THREE.Vector3();
  camera.getWorldDirection(f);
  if (Math.abs(f.x) < 1e-6 && Math.abs(f.y) < 1e-6) f.copy(camera.up);       // straight down: use the camera's up
  const fwd = Math.abs(f.x) > Math.abs(f.y) ? [Math.sign(f.x), 0] : [0, Math.sign(f.y)];
  const right = [fwd[1], -fwd[0]];
  const s = gridInfo.step;
  const pl = [...place[selected]];
  pl[0] += (dx * right[0] + dy * fwd[0]) * s;
  pl[1] += (dx * right[1] + dy * fwd[1]) * s;
  place[selected] = snap(selected, pl);
  commitPlacement();
}

function turnSelected(dir) {                  // +1 = 90° anticlockwise seen from above
  if (!place) return;
  if (!selected) select("A");
  const u = selected, [a, b, c, d] = footprint(u);
  const t = ((place[u][2] + 90 * dir) % 360 + 360) % 360;
  const [lx0, ly0, lx1, ly1] = turnedBox(u, t);
  const w = lx1 - lx0, h = ly1 - ly0;
  place[u] = snap(u, [Math.round((a + c) / 2 - w / 2), Math.round((b + d) / 2 - h / 2), t]);
  commitPlacement();
}

function initGridEditor() {
  const el = renderer.domElement, ray = new THREE.Raycaster(), floor = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0);
  let drag = null;
  const ndc = (e) => {
    const r = el.getBoundingClientRect();
    return new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
  };
  const floorPoint = (e) => {
    ray.setFromCamera(ndc(e), camera);
    return ray.ray.intersectPlane(floor, new THREE.Vector3());
  };
  // capture phase: decide before OrbitControls whether this press drags a block or orbits the view
  el.addEventListener("pointerdown", (e) => {
    if (!place || e.button !== 0) return;
    ray.setFromCamera(ndc(e), camera);
    const hit = ray.intersectObjects(Object.values(units), true).find((h) => h.object.isMesh);
    if (!hit) return;
    let o = hit.object;
    while (o.parent && !Object.values(units).includes(o)) o = o.parent;
    const u = Object.keys(units).find((k) => units[k] === o);
    const p0 = floorPoint(e);
    if (!u || !p0) return;
    select(u);
    drag = { u, p0, start: [...place[u]], id: e.pointerId };
    controls.enabled = false;
    el.setPointerCapture(e.pointerId);
    e.stopImmediatePropagation();
  }, { capture: true });
  el.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const p = floorPoint(e);
    if (!p) return;
    const s = gridInfo.step;
    const pl = [drag.start[0] + Math.round((p.x - drag.p0.x) / s) * s, drag.start[1] + Math.round((p.y - drag.p0.y) / s) * s,
                drag.start[2]];
    const next = snap(drag.u, pl);
    if (next[0] !== place[drag.u][0] || next[1] !== place[drag.u][1]) {
      place[drag.u] = next;
      applyPlacement(drag.u);
      paintUnits();
    }
  });
  const end = (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    drag = null;
    controls.enabled = true;
    commitPlacement();
  };
  el.addEventListener("pointerup", end);
  el.addEventListener("pointercancel", end);

  window.addEventListener("keydown", (e) => {
    if (e.target.closest?.("input, select, textarea") || e.ctrlKey || e.metaKey || e.altKey) return;
    const k = e.key.toLowerCase(), n = e.shiftKey ? 5 : 1;
    const moves = { arrowleft: [-1, 0], a: [-1, 0], arrowright: [1, 0], d: [1, 0], arrowup: [0, 1], w: [0, 1],
                    arrowdown: [0, -1], s: [0, -1] };
    if (moves[k] && selected) moveSelected(moves[k][0] * n, moves[k][1] * n);   // nothing selected: arrows scroll
    else if (k === "q" && selected) turnSelected(1);
    else if ((k === "e" || k === "r") && selected) turnSelected(-1);
    else if (k === "1") select("A");
    else if (k === "2") select("BC");
    else if (k === "escape") select(null);
    else return;
    e.preventDefault();
  });
  for (const b of document.querySelectorAll("#grid-tools [data-unit]"))
    b.addEventListener("click", () => select(selected === b.dataset.unit ? null : b.dataset.unit));
  for (const b of document.querySelectorAll("#grid-tools [data-move]"))
    b.addEventListener("click", () => moveSelected(...b.dataset.move.split(",").map(Number)));
  for (const b of document.querySelectorAll("#grid-tools [data-turn]"))
    b.addEventListener("click", () => turnSelected(+b.dataset.turn));
  $("#place-reset").addEventListener("click", () => {
    if (!gridInfo) return;
    place = structuredClone(gridInfo.default);
    commitPlacement();
    toast("Blocks back to straight, end-on to the bed");
  });
}

// ---------------------------------------------------------------- actions
$("#explode").addEventListener("click", (e) => {
  explodeTarget = explodeTarget ? 0 : 1;
  e.currentTarget.setAttribute("aria-pressed", String(!!explodeTarget));
});
$("#fit").addEventListener("click", fit);
$("#view-side").addEventListener("click", () => setView("side"));
$("#view-iso").addEventListener("click", () => setView("iso"));
$("#view-plan").addEventListener("click", () => setView("plan"));

$("#reset").addEventListener("click", () => {
  params = { ...defaults };
  try { localStorage.removeItem("ramp-params"); } catch { /* ignore */ }
  buildForm();
  schedulePreview(0);
});

$("#save").addEventListener("click", () => {
  download(new Blob([JSON.stringify(params, null, 2)], { type: "application/json" }), `${$("#config-id").textContent}_params.json`);
});

$("#load").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  try {
    params = { ...defaults, ...JSON.parse(await file.text()) };
    buildForm();
    schedulePreview(0);
    toast(`Loaded ${file.name}`);
  } catch (err) {
    toast(`Could not read ${file.name}: ${err.message}`);
  }
  e.target.value = "";
});

$("#export").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  const label = btn.textContent;
  btn.textContent = "Generating… (≈30 s)";
  try {
    const res = await fetch("/api/export", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(params),
    });
    if (!res.ok) throw new Error((await res.json()).detail || res.statusText);
    const name = (res.headers.get("content-disposition") || "").match(/filename="?([^";]+)/)?.[1] || "ramp.zip";
    download(await res.blob(), name);
    toast(`Exported ${name}`);
  } catch (err) {
    toast(`Export failed: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
});

// ---------------------------------------------------------------- AI photo render
function viewerSnapshot(maxSide = 1536) {
  // the WebGL canvas is transparent: paint it over the page background, capped in size
  helpers.visible = false;                    // no CAD grid, outlines or highlights in the photo
  paintUnits(true);
  renderer.render(scene, camera);
  const src = renderer.domElement;
  const k = Math.min(1, maxSide / Math.max(src.width, src.height));
  const c = document.createElement("canvas");
  c.width = Math.round(src.width * k);
  c.height = Math.round(src.height * k);
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#f4f1ec";
  ctx.fillRect(0, 0, c.width, c.height);
  ctx.drawImage(src, 0, 0, c.width, c.height);
  helpers.visible = true;
  paintUnits();
  return { image: c.toDataURL("image/jpeg", 0.92), w: c.width, h: c.height };   // JPEG keeps requests small
}

// Reference photos: shrunk in the browser (longest side 1536 px, JPEG) so the request stays small.
let aiMaxRefs = 4;
const REF_ROLES = [["room", "Room"], ["style", "Style / light"], ["material", "Material"], ["other", "Other"]];
const ROLE_NAMES = { view: "the 3D view", room: "room photo", style: "style reference", material: "material reference", other: "reference" };
let aiRefs = [];   // { image: dataURL, role, w, h }
let aiOpts = { aspect_ratios: [], image_sizes: [], models: [], default_model: "" };
let promptEdited = false, promptTimer = null, promptSeq = 0;

function setupAi(opts) {
  if (!opts) return;
  aiOpts = opts;
  aiMaxRefs = opts.max_references || 4;
  $("#ai-ref-max").textContent = aiMaxRefs;
  $("#ai-models").innerHTML = opts.models.map((m) => `<option value="${m.id}">${m.label}</option>`).join("");
  $("#ai-model").value = opts.default_model;
  $("#ai-models-hint").textContent = "Models: " + opts.models.map((m) => `${m.id} (${m.label})`).join("; ") +
    ". You can type any other Gemini image model id.";
  $("#ai-aspect").insertAdjacentHTML("beforeend", opts.aspect_ratios.map((r) => `<option>${r}</option>`).join(""));
  $("#ai-size").insertAdjacentHTML("beforeend", opts.image_sizes.map((r) => `<option>${r}</option>`).join(""));
  updateModeHint();
}

const aiMode = () => document.querySelector('input[name="ai-mode"]:checked').value;
const hasRoom = () => aiRefs.some((r) => r.role === "room");

function updateModeHint() {
  const m = aiMode();
  const hint = m === "room" && !hasRoom()
    ? "Add a reference image tagged Room: that photo is what the ramp gets placed into. Without one this runs as a New photo."
    : m === "room" ? "The ramp is added to your room photo; the 3D view tells the model what the ramp looks like."
    : m === "generate" ? "A new real-looking photo. Room photos guide the setting; it won't be the identical view."
    : "Keeps the 3D view's camera and the ramp's exact shape, and makes everything photo-real.";
  $("#ai-mode-hint").textContent = hint;
}

function shrinkImage(file, maxSide = 1536) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.onload = () => {
      const k = Math.min(1, maxSide / Math.max(img.naturalWidth, img.naturalHeight));
      const c = document.createElement("canvas");
      c.width = Math.max(1, Math.round(img.naturalWidth * k));
      c.height = Math.max(1, Math.round(img.naturalHeight * k));
      const ctx = c.getContext("2d");
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, c.width, c.height);
      ctx.drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      resolve({ image: c.toDataURL("image/jpeg", 0.85), w: c.width, h: c.height });
    };
    img.onerror = () => { URL.revokeObjectURL(url); reject(new Error(`${file.name} is not a readable image`)); };
    img.src = url;
  });
}

function aiChanged() { updateModeHint(); refreshPrompt(); }

function drawRefs() {
  const list = $("#ai-ref-list");
  list.innerHTML = "";
  aiRefs.forEach((r, i) => {
    const box = document.createElement("div");
    box.className = "ai-ref";
    box.innerHTML = `<img alt="Reference image ${i + 1}">
      <div class="ai-ref-row"><select aria-label="How to use reference ${i + 1}">${REF_ROLES.map(([v, t]) =>
        `<option value="${v}" ${v === r.role ? "selected" : ""}>${t}</option>`).join("")}</select>
      <button type="button" aria-label="Remove reference ${i + 1}">✕</button></div>`;
    box.querySelector("img").src = r.image;
    box.querySelector("select").addEventListener("change", (e) => { r.role = e.target.value; aiChanged(); });
    box.querySelector("button").addEventListener("click", () => { aiRefs.splice(i, 1); drawRefs(); aiChanged(); });
    list.appendChild(box);
  });
  $(".ai-add").style.display = aiRefs.length >= aiMaxRefs ? "none" : "";
}

$("#ai-ref-file").addEventListener("change", async (e) => {
  const files = [...e.target.files];
  e.target.value = "";
  for (const f of files) {
    if (aiRefs.length >= aiMaxRefs) { toast(`Up to ${aiMaxRefs} reference images.`); break; }
    try {
      const firstRoom = !hasRoom();
      aiRefs.push({ ...(await shrinkImage(f)), role: firstRoom ? "room" : "style" });
      // a room photo usually means "show it in my room"
      if (firstRoom && aiMode() === "repaint") document.querySelector('input[name="ai-mode"][value="room"]').checked = true;
    } catch (err) { toast(err.message); }
  }
  drawRefs();
  aiChanged();
});

document.querySelectorAll('input[name="ai-mode"]').forEach((el) => el.addEventListener("change", aiChanged));
$("#ai-style").addEventListener("input", () => refreshPrompt());
$("#ai-view").addEventListener("change", aiChanged);
$("#ai-prompt-box").addEventListener("toggle", () => { if ($("#ai-prompt-box").open) refreshPrompt(0); });
$("#ai-prompt").addEventListener("input", () => { promptEdited = true; $("#ai-prompt-state").textContent = "edited: sent as written"; });
$("#ai-prompt-reset").addEventListener("click", () => {
  promptEdited = false;
  $("#ai-prompt-state").textContent = "automatic";
  refreshPrompt(0);
});

function refreshPrompt(delay = 300) {
  clearTimeout(promptTimer);
  promptTimer = setTimeout(async () => {
    const seq = ++promptSeq;
    try {
      const res = await fetch("/api/render/prompt", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ params, style: $("#ai-style").value, roles: aiRefs.map((r) => r.role),
                               mode: aiMode(), include_view: $("#ai-view").checked }),
      });
      const data = await res.json();
      if (seq !== promptSeq || !res.ok) return;
      $("#ai-order").textContent = "Images sent, in order: " +
        data.images.map((w, i) => `${i + 1} = ${ROLE_NAMES[w] || w}`).join(", ") + ".";
      if (!promptEdited) $("#ai-prompt").value = data.prompt;
    } catch { /* offline: keep the old text */ }
  }, delay);
}

const ratioOf = (r) => { const [a, b] = r.split(":").map(Number); return a / b; };
function nearestRatio(w, h) {
  if (!w || !h || !aiOpts.aspect_ratios.length) return undefined;
  const t = Math.log(w / h);
  return aiOpts.aspect_ratios.reduce((best, r) =>
    Math.abs(Math.log(ratioOf(r)) - t) < Math.abs(Math.log(ratioOf(best)) - t) ? r : best);
}

function numberOrNull(el) { return el.value.trim() === "" ? null : Number(el.value); }

function addResult(data, settings) {
  const box = document.createElement("div");
  box.className = "ai-result";
  const ext = data.image.startsWith("data:image/jpeg") ? "jpg" : "png";
  box.innerHTML = `<img alt="AI photo-realistic render of the ramp">
    <div class="ai-row"><a class="btn" download="ramp_render.${ext}">Save image</a>
      <span class="muted"></span></div>`;
  box.querySelector("img").src = data.image;
  box.querySelector("img").addEventListener("click", async () =>
    window.open(URL.createObjectURL(await (await fetch(data.image)).blob()), "_blank"));
  box.querySelector("a").href = data.image;
  box.querySelector("span").textContent = [data.model, settings, data.note].filter(Boolean).join(" · ");
  $("#ai-out").prepend(box);
  while ($("#ai-out").children.length > 8) $("#ai-out").lastElementChild.remove();
  box.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

$("#ai-run").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  const mode = aiMode();
  const includeView = $("#ai-view").checked;
  if (!includeView && !aiRefs.length) { toast("Send the 3D view or add a reference image."); return; }
  const shot = includeView ? viewerSnapshot() : null;
  let aspect = $("#ai-aspect").value || null;
  if (aspect === "auto") {
    const room = aiRefs.find((r) => r.role === "room");
    const base = mode === "room" && room ? room : shot || aiRefs[0];
    aspect = nearestRatio(base.w, base.h) || null;
  }
  const count = Number($("#ai-count").value) || 1;
  const seed = numberOrNull($("#ai-seed"));
  const body = {
    params, mode, include_view: includeView, image: shot ? shot.image : "",
    style: $("#ai-style").value,
    references: aiRefs.map(({ image, role }) => ({ image, role })),
    prompt: promptEdited ? $("#ai-prompt").value : null,
    model: $("#ai-model").value.trim() || null,
    aspect_ratio: aspect, image_size: $("#ai-size").value || null,
    temperature: numberOrNull($("#ai-temp")), thinking: $("#ai-think").value || null,
  };
  const settings = [aspect, body.image_size, body.temperature != null ? `temp ${body.temperature}` : ""].filter(Boolean).join(", ");
  btn.disabled = true;
  let done = 0, failed = 0;
  const status = () => { $("#ai-status").textContent = `Rendering ${count > 1 ? `${done + failed}/${count}` : ""} with ${body.model || "the default model"}… this can take up to a minute.`; };
  status();
  // one request per image: each is its own server call, which keeps every response under the size limit
  await Promise.all(Array.from({ length: count }, async (_, i) => {
    try {
      const res = await fetch("/api/render", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...body, seed: seed == null ? null : seed + i }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || data.detail?.[0]?.msg || res.statusText);
      done++;
      addResult(data, settings + (seed == null ? "" : `, seed ${seed + i}`));
    } catch (err) {
      failed++;
      toast(`Render failed: ${err.message}`);
    }
    status();
  }));
  btn.disabled = false;
  $("#ai-status").textContent = failed ? `${done} done, ${failed} failed.` : "";
});

function download(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), 3500);
}

init();
