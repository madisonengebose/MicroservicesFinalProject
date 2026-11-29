/* Paint Match - single-page web client.
 *
 * Talks to two services through the nginx gateway:
 *   /api/...          -> paint-service   (auth, paints, projects, admin stats)
 *   /api/palette/...  -> palette-service (extract, match, analyze, admin stats)
 */
"use strict";

const API = "/api";
const TOKEN_KEY = "pm_token";
const USER_KEY = "pm_user";

const STARTER_SET = [
  ["Titanium White", "#f4f4ef"], ["Mars Black", "#2b2b2b"], ["Payne's Gray", "#3e4b57"],
  ["Ultramarine Blue", "#2a3b8f"], ["Phthalo Blue", "#123a7a"], ["Cerulean Blue", "#2a7ab0"],
  ["Phthalo Green", "#123f36"], ["Sap Green", "#4f6b2a"], ["Lemon Yellow", "#f4e04d"],
  ["Cadmium Yellow Medium", "#f2c200"], ["Yellow Ochre", "#c99a3b"], ["Cadmium Orange", "#ec7a1c"],
  ["Cadmium Red Medium", "#c62a2a"], ["Alizarin Crimson", "#8e1f2f"], ["Quinacridone Magenta", "#8e2a5e"],
  ["Dioxazine Purple", "#3f2a5c"], ["Raw Sienna", "#b5793a"], ["Burnt Sienna", "#8a3f22"],
  ["Raw Umber", "#6b5a3e"], ["Burnt Umber", "#4e3324"],
];

const state = {
  token: localStorage.getItem(TOKEN_KEY),
  user: JSON.parse(localStorage.getItem(USER_KEY) || "null"),
  paints: [],
  editingPaintId: null,
  imageFile: null,
  imageUrl: null,
  k: 5,
  showOptions: false,
  analysis: null,
  choices: [],
  imageCache: new Map(),
};

const $ = (sel, root = document) => root.querySelector(sel);
const view = () => $("#view");

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.className = bad ? "bad" : ""), 3200);
}

async function api(path, { method = "GET", json, form, blob } = {}) {
  const headers = {};
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let body;
  if (json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(json); }
  if (form) body = form;
  const res = await fetch(API + path, { method, headers, body });
  if (res.status === 401 && state.token) {
    signOut();
    throw new Error("Your session expired - please sign in again.");
  }
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") msg = data.detail;
      else if (Array.isArray(data.detail)) msg = data.detail.map(d => d.msg.replace(/^Value error, /, "")).join("; ");
    } catch { /* not JSON */ }
    throw new Error(msg);
  }
  if (res.status === 204) return null;
  return blob ? res.blob() : res.json();
}

async function withBusy(button, fn) {
  const label = button.innerHTML;
  button.disabled = true;
  button.innerHTML = `<span class="spinner"></span> ${label}`;
  try { return await fn(); }
  catch (e) { toast(e.message, true); }
  finally { button.disabled = false; button.innerHTML = label; }
}

function strip(colors) {
  return `<div class="palette-strip">${colors.map(c =>
    `<span style="background:${esc(c.hex)};flex:${Math.max(c.share ?? 1 / colors.length, 0.02)}"></span>`).join("")}</div>`;
}

function qualityText(q) {
  return { great: "Great match", good: "Good match", fair: "Rough match", none: "No close match" }[q] || q;
}


function saveSession(token, user) {
  state.token = token; state.user = user;
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

function signOut() {
  state.token = null; state.user = null; state.paints = []; state.analysis = null;
  localStorage.removeItem(TOKEN_KEY); localStorage.removeItem(USER_KEY);
  state.imageCache.forEach(url => URL.revokeObjectURL(url));
  state.imageCache.clear();
  location.hash = "";
  route();
}

const routes = { paints: renderPaints, analyze: renderAnalyze, projects: renderProjects, admin: renderAdmin };

function route() {
  const signedIn = Boolean(state.token);
  $("#topbar").hidden = !signedIn;
  if (!signedIn) return renderAuth();

  $("#who-name").textContent = state.user?.username || "";
  $("#nav-admin").hidden = !state.user?.is_admin;

  const [name, id] = location.hash.replace(/^#\/?/, "").split("/");
  const page = routes[name] ? name : "analyze";
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("active", a.dataset.route === page));
  if (page === "projects" && id) return renderProjectDetail(Number(id));
  routes[page]();
}

window.addEventListener("hashchange", route);
document.addEventListener("DOMContentLoaded", () => {
  $("#sign-out").addEventListener("click", signOut);
  route();
});

function renderAuth() {
  const sunset = ["#f4b393", "#e8a0a8", "#b4a7d6", "#2b3a55", "#8a8d91"];
  view().innerHTML = `
    <div class="auth-wrap">
      <section class="hero">
        <div class="name"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span> Paint Match</div>
        <h1>Paint with what you have.</h1>
        <p class="muted">Upload a reference photo, see its main colors, and find the closest paints
          you already own - before you buy anything new.</p>
        <div class="strip">${sunset.map(c => `<span style="background:${c}"></span>`).join("")}</div>
        <p class="small muted">Matches compare digital swatches, so treat them as a starting point
          and test on paper or canvas.</p>
      </section>
      <section class="card">
        <h2>Sign in</h2>
        <form id="auth-form" class="stack" novalidate>
          <div><label for="username">Username</label>
            <input id="username" type="text" required autocomplete="username" autocapitalize="off" spellcheck="false" maxlength="30">
            <div class="small muted" style="margin-top:.3rem">New here? Just pick a username and you're in.</div></div>
          <div id="pw-wrap" hidden><label for="password">Password</label>
            <input id="password" type="password" autocomplete="current-password"></div>
          <div class="error" id="auth-error"></div>
          <button class="primary" type="submit">Continue</button>
        </form>
      </section>
    </div>`;

  $("#username").focus();
  $("#auth-form").addEventListener("submit", async e => {
    e.preventDefault();
    const err = $("#auth-error");
    const username = $("#username").value.trim();
    const password = $("#password").value;
    if (!/^[A-Za-z0-9_.-]{3,30}$/.test(username)) {
      err.textContent = "Usernames are 3-30 characters: letters, numbers, . _ or -";
      return;
    }
    const body = { username };
    if (password) body.password = password;
    try {
      const res = await api("/auth/login", { method: "POST", json: body });
      saveSession(res.access_token, res.user);
      location.hash = res.new_account ? "#/paints" : "#/analyze";
      route();
    } catch (ex) {
      if (ex.message === "This account needs a password") {
        $("#pw-wrap").hidden = false;
        $("#password").focus();
        err.textContent = "";
      } else {
        err.textContent = ex.message;
      }
    }
  });
}

async function loadPaints() {
  state.paints = await api("/paints");
  return state.paints;
}

async function renderPaints() {
  view().innerHTML = `<h1>My Paints</h1><p class="muted">Loading your collection...</p>`;
  try { await loadPaints(); } catch (e) { return toast(e.message, true); }
  const editing = state.paints.find(p => p.id === state.editingPaintId);

  view().innerHTML = `
    <h1>My Paints</h1>
    <p class="muted">Add the paints you own so they can be matched to your photos.</p>
    <div class="grid-2">
      <form class="card" id="paint-form">
        <h2>${editing ? "Edit paint" : "Add a paint"}</h2>
        <div class="field"><label for="p-name">Name</label>
          <input id="p-name" type="text" required maxlength="120" placeholder="e.g. Payne's Gray" value="${esc(editing?.name)}"></div>
        <div class="field"><label for="p-brand">Brand <span class="muted">(optional)</span></label>
          <input id="p-brand" type="text" maxlength="120" placeholder="e.g. Liquitex Basics" value="${esc(editing?.brand)}"></div>
        <div class="field"><label for="sw-file">Swatch photo <span class="muted">(optional)</span></label>
          <label class="drop swatch-drop" id="sw-drop" for="sw-file">
            <span id="sw-empty">Drop a swatch image here, click to upload, or paste one with Cmd+V</span>
            <canvas id="sw-canvas" hidden title="Click to pick a different spot"></canvas>
          </label>
          <input type="file" id="sw-file" accept="image/*" hidden>
          <div class="small muted" id="sw-note" style="margin-top:.3rem"></div>
        </div>
        <div class="field"><label for="p-hex">Swatch color</label>
          <div class="color-field">
            <input type="color" id="p-color" value="${esc(editing?.hex || "#536878")}" aria-label="Pick swatch color">
            <input type="text" id="p-hex" value="${esc(editing?.hex || "#536878")}" pattern="#[0-9a-fA-F]{6}" maxlength="7" required>
            ${window.EyeDropper ? `<button type="button" class="ghost small" id="eyedrop" title="Pick a color from anywhere on screen">Eyedropper</button>` : ""}
          </div>
          <div class="small muted" style="margin-top:.35rem">Or pick the color yourself.</div>
        </div>
        <div class="error" id="paint-error"></div>
        <div class="row">
          <button class="primary" type="submit">${editing ? "Save changes" : "Add paint"}</button>
          ${editing ? `<button type="button" class="ghost" id="cancel-edit">Cancel</button>` : ""}
        </div>
      </form>

      <section>
        <div class="row" style="margin-bottom:.75rem">
          <h2 style="margin:0">${state.paints.length} paint${state.paints.length === 1 ? "" : "s"}</h2>
          <span class="spacer"></span>
          <button class="ghost small" id="starter">Add a starter set</button>
        </div>
        ${state.paints.length ? `<div class="paint-list">${state.paints.map(p => `
          <div class="card paint">
            <div class="swatch" style="background:${esc(p.hex)}"></div>
            <div class="meta">
              <div class="name" title="${esc(p.name)}">${esc(p.name)}</div>
              <div class="sub">${esc(p.brand || "No brand")} · <span class="hex">${esc(p.hex)}</span></div>
            </div>
            <div class="actions">
              <button class="link small" data-edit="${p.id}">Edit</button>
              <button class="link small" data-del="${p.id}" style="color:var(--none)">Delete</button>
            </div>
          </div>`).join("")}</div>`
        : `<div class="card empty">Your paint list is empty. Add your first paint, or start with the starter set.</div>`}
      </section>
    </div>`;

  const color = $("#p-color"), hex = $("#p-hex");
  const swFile = $("#sw-file"), swDrop = $("#sw-drop");
  swFile.addEventListener("change", () => useSwatchImage(swFile.files[0]));
  ["dragenter", "dragover"].forEach(ev => swDrop.addEventListener(ev, e => { e.preventDefault(); swDrop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => swDrop.addEventListener(ev, e => { e.preventDefault(); swDrop.classList.remove("over"); }));
  swDrop.addEventListener("drop", e => useSwatchImage(e.dataTransfer.files[0]));
  $("#sw-canvas").addEventListener("click", e => {
    e.preventDefault();
    const canvas = e.currentTarget, box = canvas.getBoundingClientRect();
    const x = Math.round((e.clientX - box.left) * canvas.width / box.width);
    const y = Math.round((e.clientY - box.top) * canvas.height / box.height);
    const d = canvas.getContext("2d").getImageData(Math.max(0, x - 2), Math.max(0, y - 2), 5, 5).data;
    const avg = [0, 1, 2].map(c => { let t = 0, n = 0; for (let i = c; i < d.length; i += 4) { t += d[i]; n++; } return Math.round(t / n); });
    setPaintColor("#" + avg.map(v => v.toString(16).padStart(2, "0")).join(""));
    $("#sw-note").textContent = `Picked ${hex.value} from that spot.`;
  });
  color.addEventListener("input", () => (hex.value = color.value));
  hex.addEventListener("input", () => { if (/^#[0-9a-f]{6}$/i.test(hex.value)) color.value = hex.value; });
  $("#eyedrop")?.addEventListener("click", async () => {
    try { const { sRGBHex } = await new window.EyeDropper().open(); color.value = hex.value = sRGBHex; } catch { /* cancelled */ }
  });
  $("#cancel-edit")?.addEventListener("click", () => { state.editingPaintId = null; renderPaints(); });

  $("#paint-form").addEventListener("submit", async e => {
    e.preventDefault();
    const body = { name: $("#p-name").value, brand: $("#p-brand").value, hex: hex.value.toLowerCase() };
    try {
      if (editing) await api(`/paints/${editing.id}`, { method: "PUT", json: body });
      else await api("/paints", { method: "POST", json: body });
      toast(editing ? "Paint updated" : `Added ${body.name}`);
      state.editingPaintId = null;
      renderPaints();
    } catch (err) { $("#paint-error").textContent = err.message; }
  });

  view().querySelectorAll("[data-edit]").forEach(b => b.addEventListener("click", () => {
    state.editingPaintId = Number(b.dataset.edit); renderPaints(); window.scrollTo(0, 0);
  }));
  view().querySelectorAll("[data-del]").forEach(b => b.addEventListener("click", async () => {
    const p = state.paints.find(x => x.id === Number(b.dataset.del));
    if (!confirm(`Delete ${p.name} from your collection?`)) return;
    try { await api(`/paints/${p.id}`, { method: "DELETE" }); toast("Paint deleted"); renderPaints(); }
    catch (err) { toast(err.message, true); }
  }));

  $("#starter").addEventListener("click", e => withBusy(e.currentTarget, async () => {
    const have = new Set(state.paints.map(p => p.name.toLowerCase()));
    const todo = STARTER_SET.filter(([n]) => !have.has(n.toLowerCase()));
    await Promise.all(todo.map(([name, hex]) =>
      api("/paints", { method: "POST", json: { name, brand: "", hex } }).catch(() => null)));
    toast(todo.length ? `Added ${todo.length} starter paints` : "You already have the starter set");
    renderPaints();
  }));
}

function setPaintColor(value) {
  $("#p-color").value = value;
  $("#p-hex").value = value;
}

function nameFromFile(filename) {
  const base = filename.replace(/\.[a-z0-9]+$/i, "").replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim();
  if (!base || /^(image|img|download|screenshot|untitled)\b/i.test(base) || /^\d+$/.test(base)) return "";
  return base.replace(/\b\w/g, c => c.toUpperCase());
}

async function useSwatchImage(file) {
  if (!file || !file.type.startsWith("image/")) return toast("That isn't an image file", true);
  const note = $("#sw-note");

  try {
    const bmp = await createImageBitmap(file);
    const canvas = $("#sw-canvas");
    const scale = Math.min(1, 300 / bmp.width, 170 / bmp.height);
    canvas.width = Math.max(1, Math.round(bmp.width * scale));
    canvas.height = Math.max(1, Math.round(bmp.height * scale));
    canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
    canvas.hidden = false;
    $("#sw-empty").hidden = true;
  } catch { /* preview is optional; the server can still read formats the browser can't draw */ }

  const nameInput = $("#p-name");
  if (!nameInput.value.trim() && file.name) nameInput.value = nameFromFile(file.name);

  note.textContent = "Finding the paint color...";
  const form = new FormData();
  form.append("image", file);
  try {
    const res = await api("/palette/swatch", { method: "POST", form });
    setPaintColor(res.hex);
    note.textContent = `Found ${res.hex}. Not quite right? Click a spot on the image.`;
  } catch (e) {
    note.textContent = "";
    toast(e.message, true);
  }
}

document.addEventListener("paste", e => {
  if (!$("#paint-form")) return;
  const item = [...(e.clipboardData?.items || [])].find(i => i.type.startsWith("image/"));
  if (!item) return;
  e.preventDefault();
  useSwatchImage(item.getAsFile());
});


function renderAnalyze() {
  const a = state.analysis;
  view().innerHTML = `
    <h1>Photo to Palette</h1>
    <p class="muted">Upload a reference photo. You'll see its main colors and the closest paint you own for each one.</p>
    <div class="grid-2">
      <section class="card stack">
        <label class="drop" id="drop" for="file">
          ${state.imageUrl ? `<img src="${state.imageUrl}" alt="Your reference photo">`
            : `<strong>Choose a photo</strong><div class="small muted">or drag one here · JPG, PNG, up to 10 MB</div>`}
        </label>
        <input type="file" id="file" accept="image/*" hidden>
        <div><label for="k">Number of colors: <span id="k-val">${state.k}</span></label>
          <input type="range" id="k" min="3" max="8" value="${state.k}" style="width:100%"></div>
        <button class="primary" id="go" ${state.imageFile ? "" : "disabled"}>Find my paints</button>
        <p class="small muted" style="margin:0">These are digital matches, so swatch them on paper before you start.</p>
      </section>
      <section id="results">${a ? resultsHtml() : `<div class="card empty">Your palette will appear here.</div>`}</section>
    </div>`;

  const file = $("#file"), drop = $("#drop");
  const setFile = f => {
    if (!f || !f.type.startsWith("image/")) return toast("Please choose an image file", true);
    if (state.imageUrl) URL.revokeObjectURL(state.imageUrl);
    state.imageFile = f; state.imageUrl = URL.createObjectURL(f); state.analysis = null;
    renderAnalyze();
  };
  file.addEventListener("change", () => setFile(file.files[0]));
  ["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", e => setFile(e.dataTransfer.files[0]));
  $("#k").addEventListener("input", e => { state.k = Number(e.target.value); $("#k-val").textContent = state.k; });
  $("#go").addEventListener("click", e => withBusy(e.currentTarget, analyze));
  if (a) bindResults();
}

async function analyze() {
  const form = new FormData();
  form.append("image", state.imageFile);
  form.append("k", state.k);
  form.append("top_k", 3);
  state.analysis = await api("/palette/analyze", { method: "POST", form });
  state.choices = state.analysis.colors.map(c => (c.no_close_match || !c.options.length ? -1 : 0));
  $("#results").innerHTML = resultsHtml();
  bindResults();
}

function chosenPaints() {
  return state.analysis.colors.map((c, i) => (state.choices[i] >= 0 ? c.options[state.choices[i]] : null));
}

function resultsHtml() {
  const a = state.analysis;
  if (!a.paint_count) {
    return `<div class="card stack">${strip(a.colors)}
      <p>We found ${a.colors.length} main colors, but you haven't added any paints yet.</p>
      <a class="btn" href="#/paints">Add your paints</a></div>`;
  }
  const rows = a.colors.map((c, i) => {
    const shown = state.showOptions ? c.options : c.options.slice(0, 1);
    return `
      <div class="match-row">
        <div class="photo-color">
          <div class="swatch lg sq" style="background:${c.hex}"></div>
          <div><div class="hex">${c.hex}</div><div class="small muted">${Math.round(c.share * 100)}% of photo</div></div>
        </div>
        <div class="arrow" aria-hidden="true">→</div>
        <div>
          ${c.no_close_match ? `<div class="nomatch">No close match in your paints</div>
              <div class="hint" style="margin-bottom:.35rem">Nearest is ${esc(c.best.name)} (ΔE ${c.best.delta_e}). You may need to mix this one.</div>` : ""}
          ${shown.map((o, j) => `
            <label class="option ${state.choices[i] === j ? "selected" : ""}">
              <input type="radio" name="c${i}" value="${j}" ${state.choices[i] === j ? "checked" : ""}>
              <div class="swatch" style="background:${esc(o.hex)}"></div>
              <div class="meta">
                <div><strong>${esc(o.name)}</strong> <span class="small muted">${esc(o.brand)}</span>
                  <span class="badge ${o.quality}" title="CIEDE2000 color difference: lower is closer">${qualityText(o.quality)} · ΔE ${o.delta_e}</span></div>
                ${o.hint ? `<div class="hint">${esc(o.hint)}</div>` : ""}
              </div>
            </label>`).join("")}
          ${c.no_close_match ? `<label class="option ${state.choices[i] === -1 ? "selected" : ""}">
              <input type="radio" name="c${i}" value="-1" ${state.choices[i] === -1 ? "checked" : ""}>
              <div class="meta small">Leave unassigned (I'll mix it)</div></label>` : ""}
        </div>
      </div>`;
  }).join("");

  const pull = [...new Map(chosenPaints().filter(Boolean).map(p => [p.paint_id, p])).values()];
  return `
    <div class="card">
      <div class="row" style="margin-bottom:.75rem">
        <h2 style="margin:0">Your palette</h2><span class="spacer"></span>
        <div class="segmented" role="group" aria-label="How many paint suggestions to show">
          <button data-mode="single" aria-pressed="${!state.showOptions}">Closest paint</button>
          <button data-mode="options" aria-pressed="${state.showOptions}">Top 3 options</button>
        </div>
      </div>
      ${strip(a.colors)}
      <div style="margin-top:.5rem">${rows}</div>
      <p class="small muted" style="margin:.5rem 0 0">Analyzed in ${a.timing_ms.extract + a.timing_ms.match} ms against ${a.paint_count} paints.</p>
    </div>
    <div class="card" style="margin-top:1rem">
      <h3>Paints to pull out</h3>
      ${pull.length ? `<div class="pull-list">${pull.map(p => `<span class="chip"><span class="swatch sm" style="background:${esc(p.hex)}"></span>${esc(p.name)}</span>`).join("")}</div>`
        : `<p class="muted">None selected yet.</p>`}
    </div>
    <form class="card stack" id="save-form" style="margin-top:1rem">
      <h3 style="margin:0">Save as a project</h3>
      <div><label for="proj-name">Project name</label><input id="proj-name" type="text" required maxlength="200" placeholder="e.g. Lake Michigan sunset"></div>
      <div><label for="proj-notes">Notes</label><textarea id="proj-notes" placeholder="Canvas size, techniques, colors to test..."></textarea></div>
      <button class="primary" type="submit">Save project</button>
    </form>`;
}

function bindResults() {
  const results = $("#results");
  results.querySelectorAll(".segmented button").forEach(b => b.addEventListener("click", () => {
    state.showOptions = b.dataset.mode === "options";
    if (!state.showOptions) state.choices = state.choices.map(c => (c > 0 ? 0 : c));
    results.innerHTML = resultsHtml(); bindResults();
  }));
  results.querySelectorAll("input[type=radio]").forEach(r => r.addEventListener("change", () => {
    state.choices[Number(r.name.slice(1))] = Number(r.value);
    results.innerHTML = resultsHtml(); bindResults();
  }));
  $("#save-form")?.addEventListener("submit", e => {
    e.preventDefault();
    withBusy(e.submitter, saveProject);
  });
}

async function saveProject() {
  const chosen = chosenPaints();
  const palette = state.analysis.colors.map((c, i) => ({
    hex: c.hex,
    share: c.share,
    no_close_match: c.no_close_match,
    chosen: chosen[i] ? { paint_id: chosen[i].paint_id, name: chosen[i].name, brand: chosen[i].brand,
                          hex: chosen[i].hex, delta_e: chosen[i].delta_e } : null,
  }));
  const form = new FormData();
  form.append("name", $("#proj-name").value.trim());
  form.append("notes", $("#proj-notes").value);
  form.append("palette", JSON.stringify(palette));
  form.append("image", state.imageFile);
  const project = await api("/projects", { method: "POST", form });
  toast("Project saved");
  location.hash = `#/projects/${project.id}`;
}


async function projectImage(project, size = "thumb") {
  if (!project.has_image) return null;
  const key = `${project.id}:${size}`;
  if (!state.imageCache.has(key)) {
    const blob = await api(`${project.image_url}?size=${size}`, { blob: true });
    state.imageCache.set(key, URL.createObjectURL(blob));
  }
  return state.imageCache.get(key);
}

async function renderProjects() {
  view().innerHTML = `<h1>Saved Projects</h1><p class="muted">Loading...</p>`;
  let projects;
  try { projects = await api("/projects"); } catch (e) { return toast(e.message, true); }
  view().innerHTML = `
    <h1>Saved Projects</h1>
    <p class="muted">Your saved photos, palettes, and notes.</p>
    ${projects.length ? `<div class="project-grid">${projects.map(p => `
      <a class="card project-card" href="#/projects/${p.id}">
        <div class="thumb" data-thumb="${p.id}"></div>
        <div class="body">
          <h3 style="margin:0">${esc(p.name)}</h3>
          <div class="small muted">${new Date(p.updated_at).toLocaleDateString()} · ${p.palette.length} colors</div>
          ${p.palette.length ? strip(p.palette) : ""}
        </div>
      </a>`).join("")}</div>`
    : `<div class="card empty">No projects yet. <a href="#/analyze">Start from a photo</a>.</div>`}`;
  for (const p of projects) {
    projectImage(p).then(url => {
      const el = view().querySelector(`[data-thumb="${p.id}"]`);
      if (el && url) el.style.backgroundImage = `url(${url})`;
    }).catch(() => {});
  }
}

async function renderProjectDetail(id) {
  view().innerHTML = `<p class="muted">Loading project...</p>`;
  let p;
  try { p = await api(`/projects/${id}`); } catch (e) { toast(e.message, true); location.hash = "#/projects"; return; }
  const pull = [...new Map(p.palette.filter(e => e.chosen).map(e => [e.chosen.name, e.chosen])).values()];

  view().innerHTML = `
    <p><a href="#/projects">← All projects</a></p>
    <div class="row" style="margin-bottom:1rem">
      <h1 style="margin:0" id="title">${esc(p.name)}</h1><span class="spacer"></span>
      <button class="ghost small" id="rename">Rename</button>
      <button class="danger small" id="delete">Delete</button>
    </div>
    <div class="grid-2 project-detail" style="grid-template-columns: 1fr 1fr">
      <section class="stack">
        ${p.has_image ? `<img id="full" alt="Reference photo for ${esc(p.name)}">` : `<div class="card empty">No image</div>`}
        ${p.palette.length ? strip(p.palette) : ""}
      </section>
      <section class="stack">
        <div class="card">
          <h3>Palette</h3>
          ${p.palette.map(e => `
            <div class="match-row" style="grid-template-columns: 110px 22px 1fr">
              <div class="photo-color"><div class="swatch sq" style="background:${esc(e.hex)}"></div><span class="hex">${esc(e.hex)}</span></div>
              <div class="arrow">→</div>
              ${e.chosen ? `<div class="photo-color"><div class="swatch" style="background:${esc(e.chosen.hex)}"></div>
                  <div><strong>${esc(e.chosen.name)}</strong>${e.chosen.delta_e != null ? ` <span class="small muted">ΔE ${e.chosen.delta_e}</span>` : ""}</div></div>`
                : `<div class="nomatch">Mix this one</div>`}
            </div>`).join("") || `<p class="muted">No palette saved.</p>`}
        </div>
        <div class="card"><h3>Paints to pull out</h3>
          ${pull.length ? `<div class="pull-list">${pull.map(c => `<span class="chip"><span class="swatch sm" style="background:${esc(c.hex)}"></span>${esc(c.name)}</span>`).join("")}</div>` : `<p class="muted">None.</p>`}
        </div>
        <form class="card stack" id="notes-form">
          <h3 style="margin:0">Notes</h3>
          <textarea id="notes">${esc(p.notes)}</textarea>
          <div class="row"><button type="submit">Save notes</button><span class="small muted">Last updated ${new Date(p.updated_at).toLocaleString()}</span></div>
        </form>
      </section>
    </div>`;

  if (p.has_image) projectImage(p, "full").then(url => { $("#full").src = url; }).catch(() => {});
  $("#notes-form").addEventListener("submit", e => {
    e.preventDefault();
    withBusy(e.submitter, async () => {
      await api(`/projects/${id}`, { method: "PATCH", json: { notes: $("#notes").value } });
      toast("Notes saved");
    });
  });
  $("#rename").addEventListener("click", async () => {
    const name = prompt("New project name", p.name);
    if (!name || !name.trim()) return;
    try { await api(`/projects/${id}`, { method: "PATCH", json: { name } }); $("#title").textContent = name; toast("Renamed"); }
    catch (e) { toast(e.message, true); }
  });
  $("#delete").addEventListener("click", async () => {
    if (!confirm(`Delete "${p.name}"? This can't be undone.`)) return;
    try { await api(`/projects/${id}`, { method: "DELETE" }); toast("Project deleted"); location.hash = "#/projects"; }
    catch (e) { toast(e.message, true); }
  });
}


async function renderAdmin() {
  if (!state.user?.is_admin) { view().innerHTML = `<div class="card empty">Admins only.</div>`; return; }
  view().innerHTML = `<h1>Endpoint usage</h1><p class="muted">Loading...</p>`;
  const [core, palette] = await Promise.allSettled([api("/admin/stats"), api("/palette/admin/stats")]);
  const services = [core, palette].map((r, i) => (r.status === "fulfilled" ? r.value
    : { service: i ? "palette-service" : "paint-service", error: r.reason.message, endpoints: [], total_calls: 0 }));
  const all = services.flatMap(s => s.endpoints);
  const busiest = all.reduce((m, e) => (e.calls > (m?.calls ?? -1) ? e : m), null);

  view().innerHTML = `
    <div class="row"><h1 style="margin:0">Endpoint usage</h1><span class="spacer"></span>
      <button class="ghost small" id="refresh">Refresh</button>
      <button class="danger small" id="reset">Reset counters</button></div>
    <p class="muted">How many times each endpoint on both services has been called, with average and slowest response times.</p>
    <div class="stat-tiles" style="margin-bottom:1.5rem">
      ${services.map(s => `<div class="card"><div class="small muted">${s.service}</div><div class="big">${s.total_calls.toLocaleString()}</div><div class="small muted">calls</div></div>`).join("")}
      <div class="card"><div class="small muted">Users</div><div class="big">${services[0].users ?? "-"}</div><div class="small muted">accounts</div></div>
      <div class="card"><div class="small muted">Busiest endpoint</div><div style="font-weight:600;margin-top:.4rem">${busiest ? `${busiest.method} ${esc(busiest.path)}` : "-"}</div></div>
    </div>
    ${services.map(s => adminTable(s)).join("")}`;

  $("#refresh").addEventListener("click", renderAdmin);
  $("#reset").addEventListener("click", async () => {
    if (!confirm("Reset usage counters on both services?")) return;
    await Promise.allSettled([api("/admin/stats", { method: "DELETE" }), api("/palette/admin/stats", { method: "DELETE" })]);
    toast("Counters reset"); renderAdmin();
  });
}

function adminTable(s) {
  if (s.error) return `<div class="card" style="margin-bottom:1rem"><h2>${s.service}</h2><p class="error">Couldn't load: ${esc(s.error)}</p></div>`;
  const max = Math.max(1, ...s.endpoints.map(e => e.calls));
  return `
    <div class="card" style="margin-bottom:1rem;overflow-x:auto">
      <h2>${s.service}</h2>
      <table>
        <thead><tr><th>Endpoint</th><th style="width:30%">Calls</th><th class="num">Calls</th><th class="num">Errors</th>
          <th class="num">Avg ms</th><th class="num">Max ms</th><th>Last called</th></tr></thead>
        <tbody>${s.endpoints.map(e => `
          <tr><td><span class="method">${e.method}</span> ${esc(e.path)}</td>
            <td><div class="bar" style="width:${(e.calls / max) * 100}%"></div></td>
            <td class="num">${e.calls.toLocaleString()}</td><td class="num">${e.errors}</td>
            <td class="num">${e.avg_ms}</td><td class="num">${e.max_ms}</td>
            <td class="small muted">${new Date(e.last_called).toLocaleString()}</td></tr>`).join("")
          || `<tr><td colspan="7" class="muted">No calls recorded yet.</td></tr>`}
        </tbody>
      </table>
    </div>`;
}
