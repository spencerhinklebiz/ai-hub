// Builds the three.js scene for one stage from the normalised stage data.

import * as THREE from 'three';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import { toV3, FT } from './util.js';
import { surfaceMaterial, ensureEdge } from './surfaces.js';
import { buildBooth } from './booths.js';

const POST_R = 0.024; // 48 mm OD boom pole

export function buildStage(stage, shared, opts = {}) {
  const root = new THREE.Group();
  root.name = `stage:${stage.key}`;
  const out = {
    root,
    receivers: [],    // { mesh, kind: 'scrim'|'sail'|'fabric', id, centre (THREE), uvGrid? }
    occluders: [],    // meshes that block projector light
    fabricMeshes: [], // meshes beams stop on
    structure: new THREE.Group(),
    people: new THREE.Group(),
    crowd: null,
    dj: null,
    membranes: [],
    beamBlockers: [],  // solid things a beam stops at (besides fabric and the floor)
    bgBlockers: [],    // the same, from the background (set by backgrounds.js)
    scrim: null,
    sails: [],
    bounds: new THREE.Box3(),
    frontZ: 0,        // three.js z of the rig's front edge (largest z = closest to the crowd)
  };
  root.add(out.structure, out.people);

  const structMat = surfaceMaterial(shared, { albedo: 0x5a5a62 });
  const darkMat = surfaceMaterial(shared, { albedo: 0x0d0d10 });
  const lineMat = new THREE.LineBasicMaterial({ color: 0x8a8a96, transparent: true, opacity: 0.35 });
  const lines = [];

  // ---- ground
  const ground = new THREE.Mesh(ensureEdge(new THREE.PlaneGeometry(240, 240).rotateX(-Math.PI / 2)), surfaceMaterial(shared, { albedo: 0x16161a }));
  ground.name = 'ground';
  root.add(ground);
  out.fabricMeshes.push(ground);

  // ---- posts, guys, bars
  for (const p of stage.posts) {
    out.structure.add(tube(toV3(p.base), toV3(p.top), POST_R, structMat));
    for (const [a, b] of p.guys || []) lines.push(toV3(a), toV3(b));
  }
  for (const b of stage.bars) out.structure.add(tube(toV3(b.a), toV3(b.b), POST_R, structMat));

  // ---- light stands (T, straight, crank)
  for (const s of stage.stands) {
    const base = toV3(s.pos);
    const top = base.clone().add(new THREE.Vector3(0, s.height, 0));
    out.structure.add(tube(base, top, s.kind === 'C' ? 0.03 : 0.022, structMat));
    for (let k = 0; k < 3; k++) {
      const a = THREE.MathUtils.degToRad(90 + 120 * k);
      const foot = base.clone().add(new THREE.Vector3(2 * FT * Math.cos(a), 0, -2 * FT * Math.sin(a)));
      out.structure.add(tube(base.clone().add(new THREE.Vector3(0, 2.2 * FT, 0)), foot, 0.012, structMat));
    }
    if ((s.kind === 'T' || s.kind === 'C') && s.bar_width) {
      const w = s.bar_width / 2;
      out.structure.add(tube(top.clone().add(new THREE.Vector3(-w, 0, 0)), top.clone().add(new THREE.Vector3(w, 0, 0)), 0.02, structMat));
    }
  }

  // ---- ropes
  for (const rp of stage.ropes) for (let i = 0; i + 1 < rp.length; i++) lines.push(toV3(rp[i]), toV3(rp[i + 1]));

  // ---- scrim (13 x 11 grid, u across, v up / along)
  if (stage.scrim) {
    const geom = gridSurface(stage.scrim.points, 4);
    const mesh = new THREE.Mesh(geom, surfaceMaterial(shared, { albedo: 0xb8bcc4, twoSided: true, gauze: true, opacity: 0.06 }));
    mesh.name = 'scrim';
    mesh.renderOrder = 1;
    root.add(mesh);
    out.scrim = { mesh, points: stage.scrim.points, vertical: !!stage.scrim.vertical };
    out.receivers.push({ mesh, kind: 'scrim', id: 'scrim' });
    out.occluders.push(mesh);
    out.fabricMeshes.push(mesh);
    // the hem: a faint line round the edge so the gauze reads in the dark
    const P = stage.scrim.points;
    const U = P.length - 1, V = P[0].length - 1;
    const rim = [];
    for (let i = 0; i < U; i++) rim.push(toV3(P[i][0]), toV3(P[i + 1][0]), toV3(P[i][V]), toV3(P[i + 1][V]));
    for (let j = 0; j < V; j++) rim.push(toV3(P[0][j]), toV3(P[0][j + 1]), toV3(P[U][j]), toV3(P[U][j + 1]));
    const rimLines = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(rim), new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.22 }));
    root.add(rimLines);
  }

  // ---- sails (rigid triangles with scalloped edges)
  for (const s of stage.sails) {
    const corners = s.corners.map(toV3);
    const geom = sailGeometry(corners);
    const mesh = new THREE.Mesh(geom, surfaceMaterial(shared, { albedo: 0xe9e9ee, twoSided: true, edgeGlow: 0.55 }));
    mesh.name = `sail:${s.id}`;
    const centre = corners[0].clone().add(corners[1]).add(corners[2]).divideScalar(3);
    root.add(mesh);
    out.sails.push({ id: s.id, mesh, centre, size: s.size });
    out.receivers.push({ mesh, kind: 'sail', id: s.id, centre });
    out.occluders.push(mesh);
    out.fabricMeshes.push(mesh);
    for (const l of s.lines || []) lines.push(corners[l.corner], toV3(l.to));
  }

  // ---- sheer fabric pieces (earlier creature / fabric rigs)
  stage.fabrics.forEach((fb, i) => {
    const pts = fb.points.map(toV3);
    const geom = fanGeometry(pts);
    const mesh = new THREE.Mesh(geom, surfaceMaterial(shared, { albedo: 0xd8d8e0, twoSided: true, gauze: true, opacity: 0.1 }));
    mesh.name = `fabric:${i}`;
    root.add(mesh);
    out.receivers.push({ mesh, kind: 'fabric', id: `fabric ${i + 1}` });
    out.fabricMeshes.push(mesh);
  });

  // ---- membranes: big curved fabric surfaces (grid of points like the scrim)
  for (const mb of stage.membranes) {
    const geom = gridSurface(mb.points, 3);
    const gauze = mb.kind === 'gauze';
    const mesh = new THREE.Mesh(geom, surfaceMaterial(shared, gauze
      ? { albedo: 0xd0d4dc, twoSided: true, gauze: true, opacity: 0.08 }
      : { albedo: 0xe4e4ea, twoSided: true, edgeGlow: 0.2 }));
    mesh.name = `membrane:${mb.id}`;
    mesh.renderOrder = gauze ? 1 : 0;
    root.add(mesh);
    const centre = new THREE.Vector3();
    geom.computeBoundingBox(); geom.boundingBox.getCenter(centre);
    out.receivers.push({ mesh, kind: 'fabric', id: mb.id, centre, membrane: true });
    out.occluders.push(mesh);
    out.fabricMeshes.push(mesh);
    out.membranes.push({ id: mb.id, mesh, points: mb.points });
  }

  if (lines.length) root.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(lines), lineMat));

  // ---- riser, booth, DJ
  const rz = stage.riser;
  const riserH = Math.max(rz.h, 0);
  if (riserH > 0.01) {
    const riser = new THREE.Mesh(ensureEdge(new THREE.BoxGeometry(rz.w, riserH, rz.d)), darkMat);
    riser.position.copy(toV3([rz.cx, rz.cy, riserH / 2]));
    root.add(riser);
    out.occluders.push(riser);
  }
  const boothY = stage.djY - 1.6 * FT;
  const booth = buildBooth(opts.booth || 'classic', shared, sailGeometry);
  booth.group.position.copy(toV3([0, boothY, riserH]));
  root.add(booth.group);
  booth.group.updateMatrixWorld(true);
  out.booth = booth.group;
  out.occluders.push(...booth.solids);
  out.boothSolids = booth.solids;
  // every part of the table can take projection (Video tab → projector → DJ table)
  const boothCentre = new THREE.Box3().setFromObject(booth.group).getCenter(new THREE.Vector3());
  const seenMat = new Set();
  for (const m of booth.solids) {
    if (seenMat.has(m.material)) continue; // parts share materials; one receiver entry per material
    seenMat.add(m.material);
    out.receivers.push({ mesh: m, kind: 'booth', id: 'DJ table', centre: boothCentre });
  }
  for (const bs of booth.sails) {
    const centre = bs.centre.clone().applyMatrix4(booth.group.matrixWorld);
    out.sails.push({ id: bs.id, mesh: bs.mesh, centre, size: 'booth' });
    out.receivers.push({ mesh: bs.mesh, kind: 'sail', id: bs.id, centre, booth: true });
    out.occluders.push(bs.mesh);
    out.fabricMeshes.push(bs.mesh);
  }
  out.dj = djFigure(shared);
  out.djWhite = out.dj.userData.white;
  out.dj.position.copy(toV3([0, stage.djY, riserH]));
  out.people.add(out.dj);

  // ---- speaker stacks
  for (const s of stage.stacks) {
    const box = new THREE.Mesh(ensureEdge(new THREE.BoxGeometry(0.75, 2.0, 0.7)), darkMat);
    box.position.copy(toV3([s[0], s[1], 1.0]));
    root.add(box);
    out.occluders.push(box);
  }

  // ---- bounds, front edge
  root.updateMatrixWorld(true);
  const b = new THREE.Box3();
  root.traverse((o) => { if (o.isMesh && o !== ground) b.expandByObject(o); });
  out.bounds.copy(b);
  out.frontZ = frontZOf(stage);

  // ---- crowd
  out.crowd = crowd(stage, opts.crowdCount ?? 90, riserH);
  out.people.add(out.crowd);

  out.occluders.push(...out.structure.children);
  // Beams stop at the riser, booth, speaker stacks and the DJ. Not at the structure's
  // posts: a fixture mounted on one would block its own beam.
  out.beamBlockers.push(...out.occluders.filter((o) => !out.structure.children.includes(o) && !out.fabricMeshes.includes(o)));
  out.dj.traverse((o) => { if (o.isMesh) out.beamBlockers.push(o); });
  return out;
}

// The rig's front edge in three.js z (stage -y): the closest structural part to the crowd.
function frontZOf(stage) {
  if (stage.crowd && stage.crowd.round) return -(stage.riser.cy - stage.riser.d / 2);
  let minY = Infinity;
  for (const p of stage.posts) minY = Math.min(minY, p.base[1]);
  for (const s of stage.sails) for (const c of s.corners) minY = Math.min(minY, c[1]);
  for (const s of stage.stands) minY = Math.min(minY, s.pos[1]);
  if (!isFinite(minY)) minY = stage.riser.cy - stage.riser.d / 2;
  return -minY;
}

function tube(a, b, r, mat) {
  const len = a.distanceTo(b);
  const geom = ensureEdge(new THREE.CylinderGeometry(r, r, Math.max(len, 1e-3), 8, 1, true));
  const m = new THREE.Mesh(geom, mat);
  m.position.copy(a).add(b).multiplyScalar(0.5);
  m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize());
  return m;
}

// Bilinear-subdivided grid surface with uv (u across, v along).
function gridSurface(points, sub) {
  const U = points.length - 1;
  const V = points[0].length - 1;
  const nu = U * sub, nv = V * sub;
  const pos = [], uv = [], idx = [];
  const P = (i, j) => toV3(points[i][j]);
  for (let a = 0; a <= nu; a++) {
    for (let c = 0; c <= nv; c++) {
      const fu = a / sub, fv = c / sub;
      const i = Math.min(Math.floor(fu), U - 1), j = Math.min(Math.floor(fv), V - 1);
      const tu = fu - i, tv = fv - j;
      const p = P(i, j).multiplyScalar((1 - tu) * (1 - tv))
        .add(P(i + 1, j).multiplyScalar(tu * (1 - tv)))
        .add(P(i, j + 1).multiplyScalar((1 - tu) * tv))
        .add(P(i + 1, j + 1).multiplyScalar(tu * tv));
      pos.push(p.x, p.y, p.z);
      uv.push(a / nu, c / nv);
    }
  }
  for (let a = 0; a < nu; a++) for (let c = 0; c < nv; c++) {
    const k = a * (nv + 1) + c;
    idx.push(k, k + nv + 1, k + 1, k + 1, k + nv + 1, k + nv + 2);
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  g.computeVertexNormals();
  g.userData.gridUV = true;   // its texture coordinates don't overlap (the AR bake uses them)
  return ensureEdge(g);
}

// Outline of a spandex triangle: each edge sags in toward the opposite corner (offline: tri_outline, sag 0.055).
export function sailOutline(c, n = 14, sag = 0.055) {
  const pts = [];
  for (let e = 0; e < 3; e++) {
    const a = c[e], b = c[(e + 1) % 3], opp = c[(e + 2) % 3];
    const L = a.distanceTo(b);
    const mid = a.clone().add(b).multiplyScalar(0.5);
    const nv = opp.clone().sub(mid).normalize();
    for (let k = 0; k < n; k++) {
      const u = k / n;
      pts.push(a.clone().lerp(b, u).addScaledVector(nv, sag * L * 4 * u * (1 - u)));
    }
  }
  return pts;
}

function sailGeometry(corners) {
  const outline = sailOutline(corners);
  const centre = corners[0].clone().add(corners[1]).add(corners[2]).divideScalar(3);
  const R = 6;
  const pos = [], edge = [], idx = [];
  pos.push(centre.x, centre.y, centre.z); edge.push(0);
  for (let r = 1; r <= R; r++) {
    for (const p of outline) {
      const q = centre.clone().lerp(p, r / R);
      pos.push(q.x, q.y, q.z);
      edge.push(r / R);
    }
  }
  const n = outline.length;
  for (let k = 0; k < n; k++) idx.push(0, 1 + k, 1 + ((k + 1) % n));
  for (let r = 1; r < R; r++) {
    const a0 = 1 + (r - 1) * n, b0 = 1 + r * n;
    for (let k = 0; k < n; k++) {
      const k1 = (k + 1) % n;
      idx.push(a0 + k, b0 + k, b0 + k1, a0 + k, b0 + k1, a0 + k1);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('edge', new THREE.Float32BufferAttribute(edge, 1));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}

function fanGeometry(pts) {
  const pos = [], idx = [];
  for (const p of pts) pos.push(p.x, p.y, p.z);
  for (let k = 1; k + 1 < pts.length; k++) idx.push(0, k, k + 1);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  return ensureEdge(g);
}

// The DJ: a distinct white figure, arms down, headphones on (Spencer's rule).
// How much the figure glows on its own is the View tab's "DJ glow" (app.applyView).
function djFigure(shared) {
  const g = new THREE.Group();
  g.name = 'dj';
  const white = surfaceMaterial(shared, { albedo: 0xdedede, emissive: 0x262626 });
  g.userData.white = white;
  const dark = surfaceMaterial(shared, { albedo: 0x111118, emissive: 0x050508 });
  const add = (geom, mat, x, y, z) => { const m = new THREE.Mesh(ensureEdge(geom), mat); m.position.set(x, y, z); g.add(m); return m; };
  add(new THREE.CapsuleGeometry(0.17, 0.5, 4, 12), white, 0, 1.22, 0);           // torso
  add(new THREE.CapsuleGeometry(0.075, 0.68, 4, 8), white, -0.24, 1.08, 0);     // arms down
  add(new THREE.CapsuleGeometry(0.075, 0.68, 4, 8), white, 0.24, 1.08, 0);
  add(new THREE.CapsuleGeometry(0.09, 0.7, 4, 8), white, -0.1, 0.45, 0);        // legs (behind the booth)
  add(new THREE.CapsuleGeometry(0.09, 0.7, 4, 8), white, 0.1, 0.45, 0);
  add(new THREE.SphereGeometry(0.115, 16, 12), white, 0, 1.68, 0);              // head
  const band = add(new THREE.TorusGeometry(0.13, 0.018, 6, 20, Math.PI), dark, 0, 1.7, 0);
  band.rotation.y = Math.PI / 2;
  add(new THREE.CylinderGeometry(0.05, 0.05, 0.04, 12).rotateZ(Math.PI / 2), dark, -0.13, 1.66, 0);
  add(new THREE.CylinderGeometry(0.05, 0.05, 0.04, 12).rotateZ(Math.PI / 2), dark, 0.13, 1.66, 0);
  return g;
}

// Crowd silhouettes in front of the stage (some with a hand up).
// The crowd area defaults to 52′ wide × 52′ deep; a stage can set crowd: { w, d } in metres.
function crowd(stage, count, riserH) {
  const rng = mulberry32(7);
  const halfW = stage.crowd ? stage.crowd.w / 2 : 8;
  const depth = stage.crowd ? stage.crowd.d : 16;
  count = Math.round(Math.min(count * Math.max(1, (halfW * 2 * depth) / 256), count * 2.4));
  const front = -(stage.riser.cy - stage.riser.d / 2); // three z of the riser front
  const round = stage.crowd && stage.crowd.round ? stage.crowd : null;
  const cz = -stage.riser.cy;                          // in the round: the crowd's centre is the riser's
  const camZ = -(stage.djY - 24 * FT);
  const body = mergeGeometries([
    new THREE.CapsuleGeometry(0.2, 0.75, 3, 8).translate(0, 0.78, 0),
    new THREE.SphereGeometry(0.115, 10, 8).translate(0, 1.5, 0),
  ]);
  const arm = new THREE.CapsuleGeometry(0.05, 0.6, 3, 6).translate(0, 0.3, 0);
  const mat = new THREE.MeshBasicMaterial({ color: 0x040406 });
  const people = new THREE.InstancedMesh(body, mat, count);
  const arms = new THREE.InstancedMesh(arm, mat, count);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3();
  let n = 0, na = 0, guard = 0;
  while (n < count && guard++ < count * 20) {
    let x, z;
    if (round) {
      x = (rng() * 2 - 1) * halfW;
      z = cz + (rng() * 2 - 1) * depth / 2;
      if (Math.abs(x) < round.keep[0] && Math.abs(z - cz) < round.keep[1]) continue; // the clear zone round the DJ
    } else {
      x = (rng() * 2 - 1) * halfW;
      z = front + 1.4 + rng() * depth;
    }
    if (Math.hypot(x, z - camZ) < 2.6) continue; // leave the viewer some room
    const h = 0.9 + rng() * 0.22;
    m.compose(p.set(x, 0, z), q.identity(), s.set(1, h, 1));
    people.setMatrixAt(n++, m);
    if (rng() < 0.12) {
      const side = rng() < 0.5 ? -1 : 1;
      q.setFromEuler(new THREE.Euler(0, 0, side * -0.25));
      arms.setMatrixAt(na++, m.compose(p.set(x + side * 0.2, 1.3 * h, z), q, s.set(1, 1, 1)));
    }
  }
  people.count = n;
  arms.count = na;
  const g = new THREE.Group();
  g.name = 'crowd';
  g.add(people, arms);
  return g;
}

function mulberry32(a) {
  return () => {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
