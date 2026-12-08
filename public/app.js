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
    const g = prop.group || "Other";
    (groups[g] ||= []).push([key, prop]);
  }
  let first = true;
  for (const [g, fields] of Object.entries(groups)) {
    const det = document.createElement("details");
    det.className = "group";
    det.open = first || g === "Blocks" || g === "Arrangement";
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
    showMeshes(data.meshes);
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
    ["Overall ramp length (A + B)", `${data.overall_length} mm`, ""],
    ["Along the bed × into the room", `${data.along_bed} × ${data.into_room} mm`, ""],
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
  try { localStorage.setItem("ramp-params", JSON.stringify(params)); } catch { /* ignore */ }
  buildForm();
  schedulePreview(0);
  toast("Calculator sizes applied");
});

// ---------------------------------------------------------------- 3D viewer
let renderer, scene, camera, controls, group, grid, explodeT = 0, explodeTarget = 0;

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
  grid = new THREE.GridHelper(4000, 40, 0xb8b2a8, 0xd4cfc6);
  grid.rotation.x = Math.PI / 2;
  grid.material.transparent = true;
  grid.material.opacity = 0.5;
  scene.add(grid);
  group = new THREE.Group();
  scene.add(group);
  new ResizeObserver(resize).observe(host);
  resize();
  setView("iso");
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

function showMeshes(meshes) {
  for (const c of [...group.children]) { c.geometry?.dispose(); group.remove(c); }
  for (const m of meshes) {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(m.positions, 3));
    geo.setIndex(m.indices);
    geo.computeVertexNormals();
    const bed = m.material === "bed";
    const mat = new THREE.MeshStandardMaterial({ color: m.color, roughness: m.material === "carpet" || bed ? 0.95 : 0.7,
      metalness: ["screw", "steel"].includes(m.material) ? 0.6 : 0, flatShading: true });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.userData = { explode: new THREE.Vector3(...m.explode), code: m.code };
    if (!["screw", "bed"].includes(m.material)) {
      const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo, 25),
        new THREE.LineBasicMaterial({ color: 0x3a3530, transparent: true, opacity: 0.45 }));
      mesh.add(edges);
    }
    mesh.userData.bed = bed;
    group.add(mesh);
  }
  applyExplode();
  if (!showMeshes.fitted) { fit(); showMeshes.fitted = true; }
}

function applyExplode() {
  for (const m of group.children) m.position.copy(m.userData.explode).multiplyScalar(explodeT);
}

function bounds(withBed = false) {
  const box = new THREE.Box3();
  for (const m of group.children) if (withBed || !m.userData.bed) box.expandByObject(m);
  return box.isEmpty() ? new THREE.Box3(new THREE.Vector3(0, 0, 0), new THREE.Vector3(1500, 200, 600)) : box;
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
  grid.visible = false;                       // no CAD grid in the photo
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
  grid.visible = true;
  return c.toDataURL("image/png");
}

$("#ai-run").addEventListener("click", async (e) => {
  const btn = e.currentTarget;
  btn.disabled = true;
  const label = btn.textContent;
  btn.textContent = "Rendering… (≈20 s)";
  try {
    const res = await fetch("/api/render", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ params, image: viewerSnapshot(), style: $("#ai-style").value }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || res.statusText);
    $("#ai-img").src = data.image;
    $("#ai-save").href = data.image;
    $("#ai-out").hidden = false;
    $("#ai-out").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (err) {
    toast(`Render failed: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = label;
  }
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
