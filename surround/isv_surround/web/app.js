// ISV Surround control page. Talks to the engine over a WebSocket; the Rig
// tab also works with no engine (plan a layout and download it).
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const S = {
  ws: null, connected: false, schema: null, params: {}, layout: null, alignment: {}, settings: null,
  status: {}, meters: {}, objects: [], chase: null, chaseAt: 0, draft: null, sel: null, lf: null,
  alignResult: null, lastBeat: -1,
};
const ROLE_COLOR = { main: "#5b8def", sub: "#b46bff", ring: "#3ccf91", far: "#ffb547" };
const QUICK = {
  orbit: ["time", "direction", "feedback"], upmix: ["reject", "rear"], bloom: ["source", "rear"],
  bands: ["rate", "drift"], chase: ["pattern", "step", "source"], flyby: ["path", "length", "source"],
  reverb: ["decay", "far"], grains: ["density", "freeze"], pad: ["source", "spread"],
};
const TRIGGERS = { flyby: [["fire", "Fire"]], reverb: [["throw", "Throw"], ["grow", "Grow / release"]] };

// ---------------------------------------------------------------- connection
function connect() {
  const host = location.hostname || "localhost";
  const ws = new WebSocket(`ws://${host}:8765`);
  S.ws = ws;
  ws.onopen = () => { S.connected = true; setConn(); };
  ws.onclose = () => { S.connected = false; setConn(); setTimeout(connect, 2000); };
  ws.onerror = () => {};
  ws.onmessage = (m) => onMsg(JSON.parse(m.data));
}
function send(o) { if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify(o)); }
function setConn() {
  const c = $("#conn");
  c.textContent = S.connected ? (S.audio && S.audio.mode === "demo" ? "Connected (demo track)" : "Connected") : "Offline";
  c.className = S.connected ? "good" : "bad";
}

function onMsg(m) {
  if (m.t === "hello") {
    S.schema = m.schema; S.params = m.params; S.layout = m.layout; S.alignment = m.alignment;
    S.settings = m.settings; S.status = m.status; S.audio = m.audio;
    $("#version").textContent = "v" + m.status.version;
    $("#tempoSource").value = m.status.tempo_source;
    if (!S.draft || !S.draftDirty) { S.draft = clone(m.layout); }
    setConn(); buildCards(); buildPanels(); buildRig(); buildLights();
  } else if (m.t === "params") {
    S.params = m.params; syncControls();
  } else if (m.t === "layout") {
    S.layout = m.layout; S.alignment = m.alignment;
    if (!S.draftDirty) S.draft = clone(m.layout);
    buildRig();
  } else if (m.t === "settings") {
    S.settings = m.settings; buildLights();
  } else if (m.t === "tick") {
    onTick(m);
  } else if (m.t === "lfmap") {
    S.lf = m; $("#lfReport").textContent = m.report.warning || `No big cancellation zones at ${m.report.freq} Hz.`;
    drawRig();
  } else if (m.t === "error") {
    ticker("Problem: " + m.msg);
  }
}

function onTick(m) {
  const st = m.status;
  S.status = st; S.meters = m.meters; S.objects = m.objects;
  $("#bpm").textContent = st.bpm.toFixed(1);
  $("#cpu").textContent = `CPU ${st.cpu}%`;
  $("#lat").textContent = `Delay ${st.latency_ms} ms`;
  const dots = $$(".dots i");
  dots.forEach((d, i) => d.classList.toggle("on", i === st.in_bar - 1));
  if (document.activeElement !== $("#tempoSource")) $("#tempoSource").value = st.tempo_source;
  for (const ev of m.events) {
    if (ev.type === "chase") { S.chase = ev.speaker; S.chaseAt = performance.now(); }
    else if (ev.type === "drop") ticker("Drop");
    else if (ev.type === "breakdown") ticker("Breakdown");
    else if (ev.type === "fx") ticker(`${ev.name}: ${ev.state}`);
    else if (ev.type === "error") ticker("Problem: " + ev.msg);
  }
  $("#alignStatus").textContent = st.align === "idle" ? "" : st.align;
  if ("align_result" in m && m.align_result) { S.alignResult = m.align_result; showAlignResults(); }
  const L = m.light || {};
  $("#lightStatus").textContent = `OSC in: ${L.osc_in || "-"} · MIDI out: ${L.midi_out || "-"} · MIDI in: ${L.midi_in || "-"} · sent ${L.sent || 0}, received ${L.received || 0}`;
  if (m.log) $("#log").textContent = m.log.join("\n");
  drawRoom();
}
let tickTimer = null;
function ticker(txt) {
  const t = $("#ticker");
  t.textContent = txt;
  clearTimeout(tickTimer);
  tickTimer = setTimeout(() => (t.textContent = ""), 4000);
}
function clone(o) { return JSON.parse(JSON.stringify(o)); }

// ---------------------------------------------------------------- controls
function setParam(key, v) { S.params[key] = v; send({ t: "set", k: key, v }); }

function control(fx, spec, compact) {
  const key = `${fx}.${spec.key}`;
  const wrap = document.createElement("div");
  wrap.className = compact ? "" : "param";
  const lab = document.createElement("label");
  lab.textContent = spec.label;
  wrap.appendChild(lab);
  let input, val;
  if (spec.kind === "float") {
    input = document.createElement("input");
    input.type = "range"; input.min = spec.min; input.max = spec.max; input.step = spec.step;
    input.value = S.params[key];
    val = document.createElement("span"); val.className = "v";
    const show = () => (val.textContent = fmt(Number(input.value), spec));
    show();
    input.oninput = () => { show(); setParam(key, Number(input.value)); };
  } else if (spec.kind === "choice") {
    input = document.createElement("select");
    for (const o of spec.options) { const op = document.createElement("option"); op.value = o; op.textContent = o.replace(/_/g, " "); input.appendChild(op); }
    input.value = S.params[key];
    input.onchange = () => setParam(key, input.value);
  } else if (spec.kind === "bool") {
    input = document.createElement("button");
    input.className = "switch" + (S.params[key] ? " on" : "");
    input.onclick = () => { const v = !S.params[key]; input.classList.toggle("on", v); setParam(key, v); };
  } else if (spec.kind === "trigger") {
    input = document.createElement("button");
    input.className = "fire"; input.textContent = spec.label;
    input.onclick = () => send({ t: "trigger", fx, a: spec.key });
    lab.textContent = "";
  }
  input.dataset.key = key;
  input.dataset.kind = spec.kind;
  if (spec.kind === "float") input.dataset.spec = JSON.stringify(spec);
  wrap.appendChild(input);
  if (val && compact) { val.style.float = "right"; lab.appendChild(val); }
  else if (val) wrap.appendChild(val);
  else if (!compact) wrap.appendChild(document.createElement("span"));
  return wrap;
}
function fmt(v, spec) {
  const d = spec.step >= 1 ? 0 : spec.step >= 0.1 ? 1 : 2;
  return v.toFixed(d) + (spec.unit ? " " + spec.unit : "");
}
function syncControls() {
  for (const el of $$("[data-key]")) {
    if (el === document.activeElement) continue;
    const v = S.params[el.dataset.key];
    if (v === undefined) continue;
    if (el.dataset.kind === "bool") el.classList.toggle("on", !!v);
    else if (el.dataset.kind === "float") {
      el.value = v;
      const sp = el.nextSibling && el.nextSibling.className === "v" ? el.nextSibling : el.parentNode.querySelector("label .v");
      if (sp) sp.textContent = fmt(Number(v), JSON.parse(el.dataset.spec));
    } else if (el.dataset.kind === "choice") el.value = v;
  }
  for (const c of $$(".card")) c.classList.toggle("on", !!S.params[c.dataset.fx + ".on"]);
}

function buildCards() {
  const box = $("#cards"); box.innerHTML = "";
  for (const [name, fx] of Object.entries(S.schema)) {
    if (name === "system") continue;
    const card = document.createElement("div");
    card.className = "card"; card.dataset.fx = name;
    const h = document.createElement("h4");
    h.textContent = fx.label;
    const onSpec = fx.params.find((p) => p.key === "on");
    const sw = control(name, onSpec, true).querySelector("button");
    h.appendChild(sw);
    card.appendChild(h);
    const b = document.createElement("div"); b.className = "blurb"; b.textContent = fx.blurb; card.appendChild(b);
    card.appendChild(control(name, fx.params.find((p) => p.key === "level"), true));
    for (const k of QUICK[name] || []) {
      const sp = fx.params.find((p) => p.key === k);
      if (sp) card.appendChild(control(name, sp, true));
    }
    const acts = document.createElement("div"); acts.className = "acts";
    for (const [a, label] of TRIGGERS[name] || []) {
      const btn = document.createElement("button"); btn.className = "fire"; btn.textContent = label;
      btn.onclick = () => send({ t: "trigger", fx: name, a });
      acts.appendChild(btn);
    }
    card.appendChild(acts);
    box.appendChild(card);
  }
  syncControls();
}

function buildPanels() {
  const box = $("#panels"); box.innerHTML = "";
  for (const [name, fx] of Object.entries(S.schema)) {
    const p = document.createElement("div"); p.className = "panel";
    const h = document.createElement("h4"); h.textContent = fx.label; p.appendChild(h);
    if (fx.blurb) { const b = document.createElement("div"); b.className = "note"; b.textContent = fx.blurb; p.appendChild(b); }
    for (const sp of fx.params) p.appendChild(control(name, sp, false));
    box.appendChild(p);
  }
}

// ---------------------------------------------------------------- maps
function geom(layout) {
  const pts = layout.speakers.filter((s) => s.render && (s.role === "main" || s.role === "ring")).map((s) => s.pos);
  if (!pts.length) return { rx: 5, ry: 5 };
  return { rx: Math.max(1, ...pts.map((p) => Math.abs(p[0]))), ry: Math.max(1, ...pts.map((p) => Math.abs(p[1]))) };
}
function view(canvas, layout, includeFar) {
  const dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth, h = canvas.clientHeight;
  if (canvas.width !== w * dpr) { canvas.width = w * dpr; canvas.height = h * dpr; }
  const pts = layout.speakers.filter((s) => includeFar || s.role !== "far").map((s) => s.pos);
  const aud = layout.audience || [[-6, -6], [6, 5]];
  pts.push([aud[0][0], aud[0][1]], [aud[1][0], aud[1][1]]);
  let xmin = Math.min(...pts.map((p) => p[0])), xmax = Math.max(...pts.map((p) => p[0]));
  let ymin = Math.min(...pts.map((p) => p[1])), ymax = Math.max(...pts.map((p) => p[1]));
  const pad = 2; xmin -= pad; xmax += pad; ymin -= pad; ymax += pad;
  const span = Math.max(xmax - xmin, ymax - ymin);
  const cx = (xmin + xmax) / 2, cy = (ymin + ymax) / 2;
  const scale = (Math.min(w, h) * dpr) / span;
  return {
    dpr, scale,
    toPx: (x, y) => [(x - cx) * scale + (w * dpr) / 2, (cy - y) * scale + (h * dpr) / 2],
    toW: (px, py) => [(px * dpr - (w * dpr) / 2) / scale + cx, cy - (py * dpr - (h * dpr) / 2) / scale],
    bounds: { xmin, xmax, ymin, ymax },
  };
}
function drawGrid(ctx, v, layout) {
  const { xmin, xmax, ymin, ymax } = v.bounds;
  ctx.strokeStyle = "#151922"; ctx.lineWidth = 1;
  for (let x = Math.ceil(xmin); x <= xmax; x++) { const [a] = v.toPx(x, 0); ctx.beginPath(); ctx.moveTo(a, 0); ctx.lineTo(a, ctx.canvas.height); ctx.stroke(); }
  for (let y = Math.ceil(ymin); y <= ymax; y++) { const [, b] = v.toPx(0, y); ctx.beginPath(); ctx.moveTo(0, b); ctx.lineTo(ctx.canvas.width, b); ctx.stroke(); }
  const aud = layout.audience || [[-6, -6], [6, 5]];
  const [ax, ay] = v.toPx(aud[0][0], aud[1][1]); const [bx, by] = v.toPx(aud[1][0], aud[0][1]);
  ctx.strokeStyle = "#2b3242"; ctx.setLineDash([6 * v.dpr, 6 * v.dpr]); ctx.strokeRect(ax, ay, bx - ax, by - ay); ctx.setLineDash([]);
  ctx.fillStyle = "#4a5266"; ctx.font = `${11 * v.dpr}px sans-serif`; ctx.fillText("STAGE", ...v.toPx(-0.8, ymax - 0.6));
}
function drawSpeaker(ctx, v, s, opts) {
  let [x, y] = v.toPx(s.pos[0], s.pos[1]);
  const { xmin, xmax, ymin, ymax } = v.bounds;
  let clipped = false;
  if (s.pos[1] < ymin || s.pos[1] > ymax || s.pos[0] < xmin || s.pos[0] > xmax) {
    clipped = true;
    [x, y] = v.toPx(Math.max(xmin + 0.8, Math.min(xmax - 0.8, s.pos[0])), Math.max(ymin + 0.8, Math.min(ymax - 0.8, s.pos[1])));
  }
  const r = 11 * v.dpr;
  const m = opts.meter;
  if (m !== undefined && m > -60) {
    const glow = Math.max(0, (m + 48) / 48);
    ctx.fillStyle = `rgba(255,122,69,${0.15 + 0.6 * glow})`;
    ctx.beginPath(); ctx.arc(x, y, r * (1.2 + glow), 0, Math.PI * 2); ctx.fill();
  }
  ctx.fillStyle = ROLE_COLOR[s.role] || "#888";
  ctx.strokeStyle = opts.selected ? "#fff" : opts.lit ? "#ffb547" : "#0a0c10";
  ctx.lineWidth = (opts.selected || opts.lit ? 3 : 2) * v.dpr;
  ctx.beginPath(); ctx.roundRect(x - r, y - r, 2 * r, 2 * r, 4 * v.dpr); ctx.fill(); ctx.stroke();
  ctx.fillStyle = "#0a0c10"; ctx.font = `bold ${10 * v.dpr}px sans-serif`; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  ctx.fillText(String(s.out), x, y);
  ctx.fillStyle = "#aab2c4"; ctx.font = `${10 * v.dpr}px sans-serif`;
  ctx.fillText(s.name + (clipped ? " ↓ far" : ""), x, y + r + 9 * v.dpr);
  ctx.textAlign = "start"; ctx.textBaseline = "alphabetic";
}

function drawRoom() {
  const c = $("#room"); if (!S.layout || !c.offsetParent) return;
  const ctx = c.getContext("2d"); const v = view(c, S.layout, false);
  ctx.clearRect(0, 0, c.width, c.height);
  drawGrid(ctx, v, S.layout);
  const lit = performance.now() - S.chaseAt < 250 ? S.chase : null;
  for (const s of S.layout.speakers) {
    const m = S.meters[s.id];
    drawSpeaker(ctx, v, s, { meter: m ? m[0] : undefined, lit: s.id === lit });
  }
  const colors = { orbit: "#5bd1ef", chase: "#ffb547", flyby: "#ff5bd1", pad: "#ffffff", grain: "#b4ff5b", throw: "#ffb547", "low-mid": "#5b8def", mid: "#3ccf91", high: "#ef5b6b" };
  for (const [name, x, y, lvl] of S.objects) {
    const [px, py] = v.toPx(x, y);
    const r = (5 + Math.min(18, Math.sqrt(lvl) * 40)) * v.dpr;
    ctx.fillStyle = colors[name] || "#fff"; ctx.globalAlpha = 0.75;
    ctx.beginPath(); ctx.arc(px, py, r, 0, Math.PI * 2); ctx.fill(); ctx.globalAlpha = 1;
  }
}

// drag pad on the perform map
(function () {
  const c = $("#room");
  let down = false, last = 0;
  const move = (e) => {
    if (!down || !S.layout) return;
    const now = performance.now(); if (now - last < 33) return; last = now;
    const r = c.getBoundingClientRect();
    const v = view(c, S.layout, false);
    const [x, y] = v.toW(e.clientX - r.left, e.clientY - r.top);
    const g = geom(S.layout);
    send({ t: "set", k: "pad.x", v: Math.max(-1, Math.min(1, x / g.rx)) });
    send({ t: "set", k: "pad.y", v: Math.max(-1, Math.min(1, y / g.ry)) });
  };
  c.addEventListener("pointerdown", (e) => { down = true; c.setPointerCapture(e.pointerId); if (!S.params["pad.on"]) setParam("pad.on", true); syncControls(); move(e); });
  c.addEventListener("pointermove", move);
  c.addEventListener("pointerup", () => (down = false));
})();

// ---------------------------------------------------------------- rig tab
const GLOBALS = [
  ["precedence_ms", "Surround lag behind mains (ms)", "number", 0.5],
  ["align_mode", "Line up for", "select", ["tower", "reference"], ["People near each speaker", "The reference spot"]],
  ["ring_level_db", "Surround level vs mains (dB)", "number", 0.5],
  ["far_level_db", "Far speaker level (dB)", "number", 0.5],
  ["lf_split", "Low end", "select", ["off", "kick_mains"], ["Full track to mains and subs", "Kick to mains, bassline to subs"]],
  ["ring_highpass_hz", "Surround low cut (Hz)", "number", 5],
  ["sub_lowpass_hz", "Sub low-pass (Hz, 0 = off)", "number", 5],
  ["speed_of_sound", "Speed of sound (m/s)", "number", 1],
];
function buildRig() {
  if (!S.draft) return;
  const g = $("#globals"); g.innerHTML = "";
  for (const [k, label, kind, a, b] of GLOBALS) {
    const l = document.createElement("label"); l.textContent = label; g.appendChild(l);
    let inp;
    if (kind === "select") {
      inp = document.createElement("select");
      a.forEach((o, i) => { const op = document.createElement("option"); op.value = o; op.textContent = b[i]; inp.appendChild(op); });
    } else { inp = document.createElement("input"); inp.type = "number"; inp.step = a; }
    inp.value = S.draft[k];
    inp.onchange = () => { S.draft[k] = kind === "number" ? Number(inp.value) : inp.value; dirty(); };
    g.appendChild(inp);
  }
  $("#micIn").textContent = (S.draft.inputs || {}).mic || 5;
  $("#alignSecs").textContent = Math.round(S.draft.speakers.length * 2.4);
  buildSpkForm(); alignTable(); drawRig();
}
function dirty() { S.draftDirty = true; alignTable(); drawRig(); }
const SPK_FIELDS = [["name", "Name", "text"], ["model", "Model", "text"], ["role", "Role", "role"], ["out", "Output", "number"],
  ["x", "Left/right (m)", "pos0"], ["y", "Back/front (m)", "pos1"], ["z", "Height (m)", "pos2"],
  ["delay_trim_ms", "Delay trim (ms)", "number"], ["gain_trim_db", "Level trim (dB)", "number"],
  ["polarity", "Polarity", "pol"], ["render", "Plays moving effects", "bool"], ["mute", "Muted", "bool"]];
function buildSpkForm() {
  const f = $("#spkForm"); f.innerHTML = "";
  const s = S.draft.speakers.find((x) => x.id === S.sel);
  if (!s) { f.innerHTML = '<p class="note">Click a speaker on the map.</p>'; return; }
  for (const [k, label, kind] of SPK_FIELDS) {
    const l = document.createElement("label"); l.textContent = label; f.appendChild(l);
    let inp;
    if (kind === "role") {
      inp = document.createElement("select");
      [["main", "Main"], ["sub", "Sub"], ["ring", "Surround"], ["far", "Far (reverb / throws)"]].forEach(([v, t]) => { const o = document.createElement("option"); o.value = v; o.textContent = t; inp.appendChild(o); });
      inp.value = s.role;
      inp.onchange = () => { s.role = inp.value; s.render = s.role === "main" || s.role === "ring"; buildSpkForm(); dirty(); };
    } else if (kind === "pol") {
      inp = document.createElement("select");
      [["1", "Normal"], ["-1", "Flipped"]].forEach(([v, t]) => { const o = document.createElement("option"); o.value = v; o.textContent = t; inp.appendChild(o); });
      inp.value = String(s.polarity || 1);
      inp.onchange = () => { s.polarity = Number(inp.value); dirty(); };
    } else if (kind === "bool") {
      inp = document.createElement("input"); inp.type = "checkbox"; inp.checked = !!s[k];
      inp.onchange = () => { s[k] = inp.checked; dirty(); };
    } else if (kind.startsWith("pos")) {
      const i = Number(kind[3]);
      inp = document.createElement("input"); inp.type = "number"; inp.step = 0.1; inp.value = s.pos[i];
      inp.onchange = () => { s.pos[i] = Number(inp.value); dirty(); };
    } else {
      inp = document.createElement("input"); inp.type = kind; if (kind === "number") inp.step = k === "out" ? 1 : 0.1;
      inp.value = s[k] ?? (kind === "number" ? 0 : "");
      inp.onchange = () => { s[k] = kind === "number" ? Number(inp.value) : inp.value; dirty(); };
    }
    f.appendChild(inp);
  }
}
function alignTable() {
  const al = Rig.computeAlignment(S.draft);
  const t = $("#alignTable");
  let h = "<tr><th>Out</th><th>Speaker</th><th>Role</th><th>Delay</th><th>Level</th><th>Distance to mains</th></tr>";
  const mc = Rig.mainCenter(S.draft);
  for (const s of S.draft.speakers) {
    const a = al[s.id];
    h += `<tr><td>${s.out}</td><td>${esc(s.name)}</td><td>${s.role}</td><td>${a.delay_ms.toFixed(1)} ms</td><td>${a.gain_db.toFixed(1)} dB</td><td>${Rig.dist(mc, s.pos).toFixed(1)} m</td></tr>`;
    if (a.note) h += `<tr><td></td><td colspan="5" class="warn">${esc(a.note)}</td></tr>`;
  }
  t.innerHTML = h;
}
function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
function drawRig() {
  const c = $("#rigmap"); if (!S.draft || !c.offsetParent) return;
  const ctx = c.getContext("2d"); const v = view(c, S.draft, true);
  ctx.clearRect(0, 0, c.width, c.height);
  if (S.lf) {
    const { xs, ys, grid } = S.lf;
    const dx = xs.length > 1 ? xs[1] - xs[0] : 0.5;
    for (let j = 0; j < ys.length; j++) for (let i = 0; i < xs.length; i++) {
      const db = grid[j][i];
      const t = Math.max(0, Math.min(1, -db / 18));
      ctx.fillStyle = `rgba(${Math.round(239 * t)},${Math.round(207 * (1 - t))},${Math.round(100 * (1 - t))},0.35)`;
      const [px, py] = v.toPx(xs[i] - dx / 2, ys[j] + dx / 2);
      ctx.fillRect(px, py, dx * v.scale + 1, dx * v.scale + 1);
    }
  }
  drawGrid(ctx, v, S.draft);
  const [rx, ry] = v.toPx(...(S.draft.reference || [0, 0]));
  ctx.strokeStyle = "#fff"; ctx.lineWidth = v.dpr; ctx.beginPath(); ctx.arc(rx, ry, 6 * v.dpr, 0, Math.PI * 2); ctx.stroke();
  for (const s of S.draft.speakers) drawSpeaker(ctx, v, s, { selected: s.id === S.sel });
}
(function () {
  const c = $("#rigmap");
  let drag = null;
  const hit = (e) => {
    const r = c.getBoundingClientRect(); const v = view(c, S.draft, true);
    const [x, y] = v.toW(e.clientX - r.left, e.clientY - r.top);
    let best = null, bd = 1e9;
    for (const s of S.draft.speakers) { const d = Math.hypot(s.pos[0] - x, s.pos[1] - y); if (d < bd) { bd = d; best = s; } }
    return { s: bd < 18 / (v.scale / v.dpr) ? best : null, x, y };
  };
  c.addEventListener("pointerdown", (e) => {
    if (!S.draft) return;
    const h = hit(e);
    if (h.s) { S.sel = h.s.id; drag = h.s; c.setPointerCapture(e.pointerId); buildSpkForm(); drawRig(); }
  });
  c.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const h = hit(e);
    drag.pos[0] = Math.round(h.x * 10) / 10; drag.pos[1] = Math.round(h.y * 10) / 10;
    S.lf = null; dirty();
  });
  c.addEventListener("pointerup", () => { if (drag) buildSpkForm(); drag = null; });
})();
$("#addSpk").onclick = () => {
  const n = S.draft.speakers.length + 1;
  const id = "spk" + Date.now().toString(36);
  S.draft.speakers.push({ id, name: `Speaker ${n}`, model: "", role: "ring", out: n, pos: [0, -4, 2.5], render: true });
  S.sel = id; buildSpkForm(); dirty();
};
$("#delSpk").onclick = () => { S.draft.speakers = S.draft.speakers.filter((s) => s.id !== S.sel); S.sel = null; buildSpkForm(); dirty(); };
$("#saveLayout").onclick = () => {
  if (!S.connected) { ticker("Not connected to the engine. Download the layout and load it later."); return; }
  send({ t: "layout", layout: S.draft }); S.draftDirty = false; ticker("Layout saved and in use.");
};
$("#downloadLayout").onclick = () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([JSON.stringify(S.draft, null, 2)], { type: "application/json" }));
  a.download = "isv-surround-layout.json"; a.click();
};
$("#uploadLayout").onchange = (e) => {
  const f = e.target.files[0]; if (!f) return;
  f.text().then((t) => { S.draft = JSON.parse(t); S.sel = null; S.lf = null; buildRig(); dirty(); ticker("Layout loaded. Save it to use it."); });
};
$("#lfBtn").onclick = () => {
  if (!S.connected) { ticker("The low-end map needs the engine running."); return; }
  send({ t: "lfmap", layout: S.draft, freq: Number($("#lfFreq").value) });
};
$("#lfClear").onclick = () => { S.lf = null; $("#lfReport").textContent = ""; drawRig(); };
$("#alignStart").onclick = () => { send({ t: "align_start" }); S.alignResult = null; $("#alignResults").innerHTML = ""; $("#alignApply").disabled = true; };
$("#alignApply").onclick = () => { send({ t: "align_apply" }); S.draftDirty = false; ticker("Measured trims applied and saved."); };
function showAlignResults() {
  const r = S.alignResult; if (!r) return;
  let h = "<tr><th>Speaker</th><th>Arrival</th><th>Level vs mains</th><th>Delay trim</th><th>Level trim</th><th></th></tr>";
  for (const [id, v] of Object.entries(r.suggested)) {
    const s = (S.layout.speakers.find((x) => x.id === id) || { name: id });
    h += `<tr><td>${esc(s.name)}</td><td>${v.arrival_ms} ms</td><td>${v.level_db} dB</td><td>${v.delay_trim_ms} ms</td><td>${v.gain_trim_db} dB</td><td class="warn">${esc(v.note || "")}</td></tr>`;
  }
  $("#alignResults").innerHTML = h;
  $("#alignApply").disabled = false;
}

// ---------------------------------------------------------------- lights tab
const AUTO_ACTIONS = [["flyby", "Fly-by"], ["reverb.throw", "Throw to the far speakers"], ["reverb.grow", "Grow the reverb"]];
function buildLights() {
  if (!S.settings) return;
  const ls = S.settings.lightsync;
  const box = $("#targets"); box.innerHTML = "";
  ls.osc_targets.forEach((t, i) => {
    const row = document.createElement("div"); row.className = "target";
    row.innerHTML = `<input type="checkbox" ${t.on ? "checked" : ""}><input value="${esc(t.name)}"><input value="${esc(t.host)}"><input type="number" value="${t.port}"><button title="Remove">×</button>`;
    const [on, name, host, port, del] = row.children;
    on.onchange = () => (t.on = on.checked); name.onchange = () => (t.name = name.value);
    host.onchange = () => (t.host = host.value); port.onchange = () => (t.port = Number(port.value));
    del.onclick = () => { ls.osc_targets.splice(i, 1); buildLights(); };
    box.appendChild(row);
  });
  const f = $("#lightForm"); f.innerHTML = "";
  const fields = [["osc_listen_port", "OSC listen port", "number"], ["midi_out", "MIDI out port name", "text"], ["midi_in", "MIDI in port name", "text"], ["send_objects", "Send moving positions", "checkbox"]];
  for (const [k, label, kind] of fields) {
    const l = document.createElement("label"); l.textContent = label; f.appendChild(l);
    const inp = document.createElement("input"); inp.type = kind;
    if (kind === "checkbox") { inp.checked = !!ls[k]; inp.onchange = () => (ls[k] = inp.checked); }
    else { inp.value = ls[k] ?? ""; inp.onchange = () => (ls[k] = kind === "number" ? Number(inp.value) : inp.value); }
    f.appendChild(inp);
  }
  const a = $("#autoForm"); a.innerHTML = "";
  for (const kind of ["on_drop", "on_breakdown"]) {
    const l = document.createElement("label"); l.textContent = kind === "on_drop" ? "When the drop hits" : "When a breakdown starts"; a.appendChild(l);
    const d = document.createElement("div");
    for (const [act, label] of AUTO_ACTIONS) {
      const id = `${kind}-${act}`;
      const cb = document.createElement("input"); cb.type = "checkbox"; cb.id = id;
      cb.checked = (S.settings.automation[kind] || []).includes(act);
      cb.onchange = () => {
        const list = new Set(S.settings.automation[kind] || []);
        cb.checked ? list.add(act) : list.delete(act);
        S.settings.automation[kind] = [...list];
      };
      const lb = document.createElement("label"); lb.htmlFor = id; lb.textContent = " " + label + "  ";
      d.appendChild(cb); d.appendChild(lb);
    }
    a.appendChild(d);
  }
}
$("#addTarget").onclick = () => { S.settings.lightsync.osc_targets.push({ name: "New target", host: "127.0.0.1", port: 9000, on: true }); buildLights(); };
$("#saveLights").onclick = () => { send({ t: "settings", lightsync: S.settings.lightsync, automation: S.settings.automation }); ticker("Saved. Port changes apply after a restart."); };
$("#lightTest").onclick = () => send({ t: "light_test" });

// ---------------------------------------------------------------- header + tabs
$("#tap").onclick = () => send({ t: "tap" });
$("#downbeat").onclick = () => send({ t: "downbeat" });
$("#tempoSource").onchange = (e) => send({ t: "tempo_source", v: e.target.value });
for (const b of $$("nav button")) {
  b.onclick = () => {
    $$("nav button").forEach((x) => x.classList.toggle("on", x === b));
    $$(".tab").forEach((t) => t.classList.toggle("on", t.id === b.dataset.tab));
    if (b.dataset.tab === "rig") drawRig();
  };
}
window.addEventListener("resize", () => { drawRoom(); drawRig(); });

// Offline start: the Rig tab still works from the default layout.
fetch("default_layout.json").then((r) => r.json()).then((lay) => {
  if (!S.draft) { S.draft = lay; S.layout = lay; buildRig(); drawRoom(); }
}).catch(() => {});
connect();
