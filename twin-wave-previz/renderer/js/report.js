// Design report: one PDF per stage for a rigger or a client. Two rendered views (the current
// camera and a high three-quarter view), a top plan and front and side elevations drawn to scale
// from the stage file (vector, so they stay sharp when zoomed), the parts list and checks, the
// fixture schedule with DMX addresses, and the projectors with their throws.
//
// Plans use the stage file's coordinates: feet from the middle of the riser, upstage at the top.
// Fixture positions include any moves made in the fixture editor.

import * as THREE from 'three';
import { toStage } from './util.js';
import { FAMILY_LABEL } from './lightkey.js';

const FT = 0.3048;
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const ft = (m) => m / FT;
const feetInches = (m) => {
  const total = Math.round(Math.abs(m) / FT * 12);
  return `${m < 0 ? '−' : ''}${Math.floor(total / 12)}′-${total % 12}″`;
};
const FAMILY_COLOUR = {
  beam: '#e0338a', flood: '#2f6bff', par: '#f0a020', uplight: '#9a4dff', bigUplight: '#6a2dd0',
  tube4: '#14b8a6', tube8: '#0e8f80', airTube: '#666', laser: '#16a34a', other: '#666',
};

// ---------- drawing to scale ----------

// project: [x, y, z] stage metres -> [u, v] in feet on the page (v up)
function drawing(stage, project, { title, width = 720, height = 420, grid = 10 }) {
  const items = [];          // { kind, pts, ... } in projected feet
  const P = (p) => project(p).map(ft);
  const add = (o) => items.push(o);

  // crowd area
  if (stage.crowd) {
    const c = stage.crowd;
    const r = stage.riser;
    const round = c.round;
    const cy = round ? r.cy : r.cy - r.d / 2 - 1.4 - c.d / 2;
    const rect = (hw, hd, z = 0) => [[-hw, cy - hd, z], [hw, cy - hd, z], [hw, cy + hd, z], [-hw, cy + hd, z]];
    add({ kind: 'area', pts: rect(c.w / 2, c.d / 2).map(P), fill: '#fde7c8', stroke: '#e8a24a' });
    if (round) add({ kind: 'area', pts: rect(c.keep[0], c.keep[1]).map(P), fill: '#ffffff', stroke: '#e8a24a', dash: true });
    add({ kind: 'label', at: P([0, cy - c.d / 2 + 0.6, 0]), text: `crowd ${Math.round(ft(c.w))}′ × ${Math.round(ft(c.d))}′`, colour: '#b46a10' });
  }
  // riser and stacks
  const r = stage.riser;
  add({ kind: 'box', min: [r.cx - r.w / 2, r.cy - r.d / 2, 0], max: [r.cx + r.w / 2, r.cy + r.d / 2, r.h], fill: '#333', stroke: '#111' });
  for (const s of stage.stacks || []) add({ kind: 'box', min: [s[0] - 0.3, s[1] - 0.35, 0], max: [s[0] + 0.3, s[1] + 0.35, 1.7], fill: '#555', stroke: '#222' });
  // fabric
  for (const m of stage.membranes) {
    const U = m.points.length - 1, V = m.points[0].length - 1;
    const rim = [];
    for (let i = 0; i <= U; i++) rim.push(m.points[i][0]);
    for (let j = 0; j <= V; j++) rim.push(m.points[U][j]);
    for (let i = U; i >= 0; i--) rim.push(m.points[i][V]);
    for (let j = V; j >= 0; j--) rim.push(m.points[0][j]);
    add({ kind: 'area', pts: rim.map(P), fill: m.kind === 'gauze' ? 'rgba(120,200,220,0.25)' : 'rgba(80,110,220,0.22)', stroke: m.kind === 'gauze' ? '#3aa0b8' : '#4060d0', width: 3.5 });  // wide, so a wall seen edge-on still shows beside its bar
  }
  for (const s of stage.sails) add({ kind: 'area', pts: s.corners.map(P), fill: 'rgba(200,60,200,0.25)', stroke: '#b030b0' });
  if (stage.scrim) {
    const S = stage.scrim.points, U = S.length - 1, V = S[0].length - 1;
    const rim = [...S.map((c) => c[0]), ...S[U], ...S.map((c) => c[V]).reverse(), ...S[0].slice().reverse()];
    add({ kind: 'area', pts: rim.map(P), fill: 'rgba(40,160,80,0.18)', stroke: '#1f9a4a', width: 2 });
  }
  // structure
  for (const p of stage.posts) {
    for (const [, g] of p.guys) add({ kind: 'line', pts: [P(p.top.map((v, i) => (i === 2 ? v * 0.8 : v))), P(g)], stroke: '#999', width: 0.6 });
    add({ kind: 'line', pts: [P(p.base), P(p.top)], stroke: '#222', width: 1.6 });
    add({ kind: 'dot', at: P(p.base), r: 2.2, fill: '#222' });
  }
  for (const b of stage.bars) add({ kind: 'line', pts: [P(b.a), P(b.b)], stroke: '#222', width: 1.4 });
  for (const rope of stage.ropes) add({ kind: 'line', pts: rope.map(P), stroke: '#777', width: 0.8 });
  // fixtures and projectors (live positions)
  for (const f of stage._fixtures) {
    if (f.a && f.b) add({ kind: 'line', pts: [P(f.a), P(f.b)], stroke: FAMILY_COLOUR[f.family], width: 2.4 });
    else add({ kind: 'dot', at: P(f.pos), r: 3, fill: FAMILY_COLOUR[f.family] || '#666' });
  }
  for (const pr of stage._projectors) {
    add({ kind: 'line', pts: [P(pr.pos), P(pr.hit)], stroke: '#1f9a4a', width: 0.8, dash: true });
    add({ kind: 'square', at: P(pr.pos), s: 6, fill: '#1f9a4a' });
    add({ kind: 'label', at: P(pr.pos), text: `P${pr.index + 1}`, colour: '#1f6a3a', dy: -6 });
  }

  // fit to the page
  const all = [];
  for (const o of items) {
    if (o.pts) all.push(...o.pts);
    if (o.at) all.push(o.at);
    if (o.min) all.push(P(o.min), P(o.max));
  }
  const xs = all.map((p) => p[0]), ys = all.map((p) => p[1]);
  const x0 = Math.min(...xs) - 4, x1 = Math.max(...xs) + 4, y0 = Math.min(...ys) - 4, y1 = Math.max(...ys) + 4;
  const scale = Math.min(width / (x1 - x0), height / (y1 - y0));
  const W = (x1 - x0) * scale, H = (y1 - y0) * scale;
  const X = (u) => ((u - x0) * scale).toFixed(1), Y = (v) => ((y1 - v) * scale).toFixed(1);
  const pts = (list) => list.map(([u, v]) => `${X(u)},${Y(v)}`).join(' ');

  const out = [];
  // grid every `grid` feet, labelled
  for (let g = Math.ceil(x0 / grid) * grid; g <= x1; g += grid) {
    out.push(`<line x1="${X(g)}" y1="0" x2="${X(g)}" y2="${H.toFixed(1)}" class="${g === 0 ? 'axis' : 'grid'}"/>`);
    out.push(`<text x="${X(g)}" y="${(H - 2).toFixed(1)}" class="gl">${g}′</text>`);
  }
  for (let g = Math.ceil(y0 / grid) * grid; g <= y1; g += grid) {
    out.push(`<line x1="0" y1="${Y(g)}" x2="${W.toFixed(1)}" y2="${Y(g)}" class="${g === 0 ? 'axis' : 'grid'}"/>`);
    out.push(`<text x="2" y="${(+Y(g) - 2).toFixed(1)}" class="gl">${g}′</text>`);
  }
  for (const o of items) {
    if (o.kind === 'area') out.push(`<polygon points="${pts(o.pts)}" fill="${o.fill}" stroke="${o.stroke}" stroke-width="${o.width || 1}"${o.dash ? ' stroke-dasharray="4 3"' : ''}/>`);
    else if (o.kind === 'line') out.push(`<polyline points="${pts(o.pts)}" fill="none" stroke="${o.stroke}" stroke-width="${o.width || 1}"${o.dash ? ' stroke-dasharray="4 3"' : ''}/>`);
    else if (o.kind === 'dot') out.push(`<circle cx="${X(o.at[0])}" cy="${Y(o.at[1])}" r="${o.r}" fill="${o.fill}"/>`);
    else if (o.kind === 'square') out.push(`<rect x="${(+X(o.at[0]) - o.s / 2).toFixed(1)}" y="${(+Y(o.at[1]) - o.s / 2).toFixed(1)}" width="${o.s}" height="${o.s}" fill="${o.fill}"/>`);
    else if (o.kind === 'label') out.push(`<text x="${X(o.at[0])}" y="${(+Y(o.at[1]) + (o.dy || 0)).toFixed(1)}" class="lb" fill="${o.colour}">${esc(o.text)}</text>`);
    else if (o.kind === 'box') {
      // the box's outline as seen in this projection
      const c = [];
      for (const x of [o.min[0], o.max[0]]) for (const y of [o.min[1], o.max[1]]) for (const z of [o.min[2], o.max[2]]) c.push(P([x, y, z]));
      const us = c.map((p) => p[0]), vs = c.map((p) => p[1]);
      const u0 = Math.min(...us), u1 = Math.max(...us), v0 = Math.min(...vs), v1 = Math.max(...vs);
      out.push(`<rect x="${X(u0)}" y="${Y(v1)}" width="${((u1 - u0) * scale).toFixed(1)}" height="${((v1 - v0) * scale).toFixed(1)}" fill="${o.fill}" stroke="${o.stroke}"/>`);
    }
  }
  return `<figure class="drawing"><svg viewBox="0 0 ${W.toFixed(1)} ${H.toFixed(1)}" width="${W.toFixed(0)}" height="${H.toFixed(0)}">${out.join('')}</svg>` +
    `<figcaption>${esc(title)} · grid ${grid}′ · 1″ on the page ≈ ${(72 / scale).toFixed(0)}′</figcaption></figure>`;
}

// ---------- renders ----------

// a 2:1 crop from the middle of the canvas, so two views fit on the first page
function render(app, camera) {
  app.rig.updateHalos(app.view, camera);
  app.renderer.render(app.scene, camera);
  const src = app.renderer.domElement;
  const w = src.width, h = Math.min(src.height, Math.round(src.width / 2));
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  c.getContext('2d').drawImage(src, 0, (src.height - h) / 2, w, h, 0, 0, w, h);
  app.rig.updateHalos(app.view, app.cam.camera);
  return c.toDataURL('image/jpeg', 0.88);
}

// The two renders. With nothing lit (Lightkey quiet, no look playing) the stage is lit with the
// Warm look for the pictures, and the laptop goes back to what it was showing.
function renders(app) {
  const lit = (app.rig.lights || []).length > 0;
  const was = { look: app.looks.look, time: app.looks.time, still: app.looks.still };
  if (!lit) {
    app.looks.freeze('warm');
    for (let k = 0; k < 4; k++) app.rig.applyDmx(app.looks.update(0), app.time, 1);
    app.rig.update(app.view, app.shared, app.cam.camera);
    app.shadows.update(app.rig.lights || []);
    app.shadows.update(app.rig.lights || []);
  }
  try {
    return { hero: render(app, app.cam.camera), aerial: render(app, aerialCamera(app)), lookName: lit ? null : (app.looks.look?.label || 'Warm') };
  } finally {
    if (!lit) { app.looks.look = was.look; app.looks.time = was.time; app.looks.still = was.still; }
  }
}

function aerialCamera(app) {
  const st = app.stage;
  const cam = app.cam.camera.clone();
  const c = st.crowd || { w: 18, d: 12 };
  const round = c.round;
  const centre = round ? new THREE.Vector3(0, 1.5, -st.riser.cy) : new THREE.Vector3(0, 2.5, -(st.riser.cy - 2));
  const span = Math.max(c.w, c.d + (round ? 0 : 8));
  cam.position.set(centre.x + span * 0.62, span * 0.62, centre.z + span * 0.85);
  cam.lookAt(centre);
  cam.updateMatrixWorld(true);
  return cam;
}

// ---------- the report ----------

export function buildReport(app) {
  const st = app.stage;
  const ray = new THREE.Raycaster();
  // live fixture positions (with fixture-editor moves) and where each projector's lens points
  st._fixtures = app.rig.items.map((it) => {
    const d = it.def;
    const { entry, profile } = app.rig.profileOf(it);
    return {
      id: d.id, kind: d.kind, family: d.family, group: d.group,
      pos: toStage(it.pos), a: d.a, b: d.b,
      universe: entry?.universe, address: entry?.address, profile: profile?.name || '',
      edited: !!it.def.edited,
    };
  });
  st._projectors = app.projection.projectors.map((p, i) => {
    const dir = new THREE.Vector3();
    p.cam.getWorldDirection(dir);
    ray.set(p.pos, dir);
    ray.far = 80;
    const hit = ray.intersectObjects(app.built.occluders, false)[0];
    const at = hit ? hit.point : p.pos.clone().addScaledVector(dir, 15);
    const throwM = hit ? hit.distance : null;
    const ratio = p.throwRatio || 1 / (2 * p.tan.x);
    const t = p.target;
    const onto = [t.scrim && 'scrim', t.sails && t.sails !== 'none' && `sails (${t.sails})`,
      t.membranes && `fabric (${t.membranes === true ? 'all' : t.membranes})`, t.booth && 'DJ table'].filter(Boolean).join(', ') || 'nothing';
    return {
      index: i, name: p.name, pos: toStage(p.pos), hit: toStage(at), throwM, ratio,
      width: throwM ? throwM / ratio : null, lumens: p.lumens, onto, enabled: p.enabled,
    };
  });

  const { hero, aerial, lookName } = renders(app);

  const plan = drawing(st, ([x, y]) => [x, y], { title: 'Top plan (upstage at the top)', width: 700, height: 520 });
  const front = drawing(st, ([x, , z]) => [x, z], { title: 'Front elevation (from the crowd)', width: 700, height: 300 });
  const side = drawing(st, ([, y, z]) => [-y, z], { title: 'Side elevation (from stage right, upstage on the left)', width: 700, height: 300 });

  const counts = {};
  for (const f of st._fixtures) counts[f.family] = (counts[f.family] || 0) + 1;
  const parts = st.parts || {};
  const crowd = st.crowd ? `${Math.round(ft(st.crowd.w))}′ × ${Math.round(ft(st.crowd.d))}′${st.crowd.round ? ', in the round' : ''}` : 'not set';
  const date = new Date().toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' });
  const list = (a) => (a && a.length ? `<ul>${a.map((x) => `<li>${esc(x)}</li>`).join('')}</ul>` : '<p class="muted">None listed.</p>');
  const height = Math.max(0, ...st.posts.map((p) => p.top[2]), ...(st.scrim ? st.scrim.points.flat().map((p) => p[2]) : [0]));

  const fixtureRows = st._fixtures.slice().sort((a, b) => (a.universe || 99) - (b.universe || 99) || (a.address || 999) - (b.address || 999))
    .map((f) => `<tr><td><span class="sw" style="background:${FAMILY_COLOUR[f.family]}"></span>${esc(f.id)}${f.edited ? ' <span class="muted">(moved)</span>' : ''}</td>` +
      `<td>${esc(FAMILY_LABEL[f.family] || f.family)}</td><td>${esc(f.profile)}</td>` +
      `<td>${f.universe ? `${f.universe}.${f.address}` : '—'}</td>` +
      `<td>${f.pos.map((v) => feetInches(v)).join(', ')}</td></tr>`).join('');
  const projRows = st._projectors.map((p) => `<tr><td>${esc(p.name)}${p.enabled ? '' : ' <span class="muted">(off)</span>'}</td>` +
    `<td>${p.pos.map((v) => feetInches(v)).join(', ')}</td><td>${esc(p.onto)}</td>` +
    `<td>${p.throwM ? feetInches(p.throwM) : '—'}</td><td>${p.ratio.toFixed(2)}:1</td><td>${p.width ? feetInches(p.width) : '—'}</td><td>${p.lumens.toLocaleString()}</td></tr>`).join('');

  const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><title>${esc(st.title)} · design report</title><style>
  @page { size: Letter; margin: 0.5in; }
  body { font: 10pt -apple-system, "Helvetica Neue", Arial, sans-serif; color: #1b1b22; margin: 0; }
  h1 { font-size: 20pt; margin: 0 0 2pt; } h2 { font-size: 13pt; margin: 14pt 0 6pt; border-bottom: 1px solid #ddd; padding-bottom: 3pt; }
  .meta { color: #555; margin: 0 0 8pt; } .muted { color: #888; }
  .idea { font-size: 10pt; line-height: 1.4; margin: 6pt 0 8pt; }
  .facts { display: flex; gap: 18pt; flex-wrap: wrap; margin: 6pt 0; } .facts div b { display: block; font-size: 12pt; }
  img.view { width: 100%; border-radius: 4pt; display: block; margin: 0 0 6pt; }
  .page { page-break-after: always; } .page:last-child { page-break-after: auto; }
  figure.drawing { margin: 0 0 10pt; } figure.drawing svg { width: 100%; height: auto; border: 1px solid #e3e3e8; }
  figcaption { color: #666; font-size: 8.5pt; margin-top: 2pt; }
  svg .grid { stroke: #eee; stroke-width: 0.5; } svg .axis { stroke: #c8c8d0; stroke-width: 0.8; }
  svg .gl { font-size: 7px; fill: #aaa; } svg .lb { font-size: 8px; font-weight: 600; }
  table { border-collapse: collapse; width: 100%; font-size: 8.5pt; } th, td { text-align: left; padding: 2.5pt 4pt; border-bottom: 1px solid #eee; vertical-align: top; }
  th { background: #f4f4f7; } .sw { display: inline-block; width: 7pt; height: 7pt; border-radius: 50%; margin-right: 4pt; vertical-align: middle; }
  .legend span { margin-right: 10pt; white-space: nowrap; } .note { background: #fff6e0; border: 1px solid #f0d58a; padding: 6pt 8pt; border-radius: 4pt; }
  ul { margin: 4pt 0; padding-left: 16pt; } li { margin: 1.5pt 0; }
  </style></head><body>
  <section class="page">
    <h1>${esc(st.title)}</h1>
    <p class="meta">${esc(st.group)} · Twin Wave Previz ${esc(app.appInfo?.version || '')} · ${esc(date)}</p>
    <img class="view" src="${hero}" alt="The stage from the current camera">
    <p class="idea">${esc(st.idea)}</p>
    <div class="facts">
      <div><b>${crowd}</b>crowd area</div>
      <div><b>${feetInches(height)}</b>tallest point</div>
      <div><b>${st.posts.length}</b>masts</div>
      <div><b>${st.sails.length + st.membranes.length + (st.scrim ? 1 : 0)}</b>fabric pieces</div>
      <div><b>${st._fixtures.length}</b>fixtures</div>
      <div><b>${st._projectors.length}</b>projectors</div>
    </div>
    <img class="view" src="${aerial}" alt="The stage from above">
    ${lookName ? `<p class="muted">Pictures lit with the built-in ${esc(lookName)} look (nothing was lit when the report was made).</p>` : ''}
  </section>
  <section class="page">
    <h2>Plan and elevations</h2>
    <p class="legend"><span><span class="sw" style="background:#222"></span>mast</span><span><span class="sw" style="background:#4060d0"></span>solid fabric</span><span><span class="sw" style="background:#3aa0b8"></span>gauze</span><span><span class="sw" style="background:#b030b0"></span>sail</span><span><span class="sw" style="background:#1f9a4a"></span>scrim, projector</span>${Object.keys(counts).map((k) => `<span><span class="sw" style="background:${FAMILY_COLOUR[k]}"></span>${esc(FAMILY_LABEL[k] || k)}</span>`).join('')}</p>
    ${plan}
  </section>
  <section class="page">
    ${front}
    ${side}
  </section>
  <section class="page">
    <h2>Parts</h2>
    <h3>From the kit</h3>${list(parts.own)}
    <h3>To buy or rent</h3>${list(parts.buy)}
    <h3>Check before building</h3>${list(parts.checks)}
    <p class="note">Mast, cable and anchor loads, fabric tension and wind are not calculated in this report. A rigger or engineer needs to check the structure before it is built.</p>
    <h2>Projectors</h2>
    <table><thead><tr><th>Projector</th><th>Position (x, y, height)</th><th>Onto</th><th>Throw</th><th>Throw ratio</th><th>Image width</th><th>Lumens</th></tr></thead><tbody>${projRows}</tbody></table>
    <p class="muted">Throw is measured along the lens axis to the first surface. Throw ratios are fitted to the surfaces unless set in the Video tab; lumens are assumed (7,000 for the G6900, 3,500 for the short throws).</p>
  </section>
  <section class="page">
    <h2>Fixtures and patch</h2>
    <p class="muted">Positions are x (right), y (upstage), height, from the middle of the riser on the floor. Addresses are universe.address from the Patch tab.</p>
    <table><thead><tr><th>Fixture</th><th>Type</th><th>Profile</th><th>DMX</th><th>Position</th></tr></thead><tbody>${fixtureRows}</tbody></table>
  </section>
  </body></html>`;
  delete st._fixtures;
  delete st._projectors;
  return html;
}
