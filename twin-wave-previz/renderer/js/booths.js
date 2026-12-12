// DJ tables. Every design keeps the same working size: a deck at about 1 m (39″)
// above the riser, about 6′ wide and 2′ deep, centred where the booth always stood.
// Each one has a solid front a projector can map, and a recessed plinth so it reads as
// one object sitting on the riser. Built with the stage's surface material, so your
// fixtures and projectors light them.
//
// Local axes (three.js): x across, y up from the riser top, z toward the crowd.
// The front is around z = +D/2; nothing goes further back than z = -D/2 (the DJ stands there).

import * as THREE from 'three';
import { surfaceMaterial, ensureEdge } from './surfaces.js';

export const BOOTHS = [
  { id: 'classic', label: 'Plain black' },
  { id: 'wood', label: 'Oak, raked front' },
  { id: 'rustic', label: 'Rustic barn wood' },
  { id: 'concrete', label: 'Brutalist concrete' },
  { id: 'thin', label: 'Thin folded steel' },
  { id: 'fins', label: 'Wave of fins' },
  { id: 'sails', label: 'Three shade sails' },
];

const W = 1.83, H = 1.0, D = 0.6;

// sailGeometry is passed in from stageBuilder (it owns the spandex triangle shape).
export function buildBooth(id, shared, sailGeometry) {
  const g = new THREE.Group();
  g.name = 'booth';
  const out = { group: g, solids: [], sails: [] };
  const mats = {};
  const mat = (hex, opts = {}) => (mats[hex + JSON.stringify(opts)] ||= surfaceMaterial(shared, { albedo: hex, ...opts }));
  const add = (geom, hex, opts) => {
    const m = new THREE.Mesh(ensureEdge(geom), mat(hex, opts));
    g.add(m);
    out.solids.push(m);
    return m;
  };
  const box = (w, h, d, x, y, z, hex, opts) => {
    const m = add(new THREE.BoxGeometry(w, h, d), hex, opts);
    m.position.set(x, y, z);
    return m;
  };
  // a solid with the side profile [[z, y], ...] (counter-clockwise seen from +x), running from x0 to x1
  const prism = (profile, x0, x1, hex, opts) => {
    const shape = new THREE.Shape(profile.map(([z, y]) => new THREE.Vector2(-z, y)));
    const geom = new THREE.ExtrudeGeometry(shape, { depth: x1 - x0, bevelEnabled: false });
    geom.rotateY(Math.PI / 2);   // shape (-z, y), extruded along x
    geom.translate(x0, 0, 0);
    geom.computeVertexNormals();
    return add(geom, hex, opts);
  };
  const rod = (a, b, r, hex) => {
    const A = new THREE.Vector3(...a), B = new THREE.Vector3(...b);
    const m = add(new THREE.CylinderGeometry(r, r, A.distanceTo(B), 10), hex);
    m.position.copy(A).add(B).multiplyScalar(0.5);
    m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), B.clone().sub(A).normalize());
    return m;
  };
  const shadowGap = (w, d, z = 0) => box(w, 0.07, d, 0, 0.035, z, 0x0b0b0c); // a dark recessed plinth

  switch (id) {
    case 'wood': {
      // a pale oak carcass whose front leans out toward the crowd, clad in tight vertical
      // battens, under a dark walnut top that overhangs a little all round
      const oak = 0xc9a36f, batten = 0xb58d5a, walnut = 0x4a3222;
      shadowGap(W - 0.12, D - 0.22, -0.04);
      const zb = -0.27, zf0 = 0.17, zf1 = 0.29, y0 = 0.07, y1 = H - 0.04;
      prism([[zb, y0], [zf0, y0], [zf1, y1], [zb, y1]], -W / 2, W / 2, oak);
      const n = 26, bw = (W - 0.02) / n;
      for (let k = 0; k < n; k++) {
        const x = -W / 2 + 0.01 + k * bw;
        prism([[zf0 - 0.01, y0 + 0.01], [zf0 + 0.014, y0 + 0.01], [zf1 + 0.014, y1], [zf1 - 0.01, y1]], x + 0.004, x + bw - 0.004, k % 3 ? batten : oak);
      }
      box(W + 0.1, 0.045, D + 0.04, 0, H - 0.0225, 0.02, walnut);
      break;
    }
    case 'rustic': {
      // weathered barn boards laid flat across the front and ends, black steel corners,
      // and a thick two-board top with a gap down the middle
      const tones = [0x6b4a2e, 0x7d5839, 0x5a3e27, 0x86603f, 0x654429, 0x73512f];
      const steel = 0x18181a;
      box(W, 0.08, D - 0.02, 0, 0.04, 0, steel);                       // a steel kick plate
      box(W - 0.09, H - 0.12, D - 0.09, 0, 0.08 + (H - 0.12) / 2, 0, 0x22170e); // the carcass behind the boards
      const rows = 6, bh = (H - 0.15) / rows;
      for (let r = 0; r < rows; r++) {
        const y = 0.08 + (r + 0.5) * bh;
        const proud = (r % 2) * 0.006;
        box(W - 0.06, bh - 0.008, 0.028, 0, y, D / 2 - 0.014 + proud, tones[r]);          // front
        for (const sx of [-1, 1]) box(0.028, bh - 0.008, D - 0.06, sx * (W / 2 - 0.014 - proud), y, 0, tones[(r + 3) % 6]); // ends
      }
      for (const sx of [-1, 1]) for (const sz of [-1, 1]) {
        box(0.05, H - 0.07, 0.006, sx * (W / 2 - 0.025), 0.04 + (H - 0.07) / 2, sz * (D / 2 + 0.003), steel);
        box(0.006, H - 0.07, 0.05, sx * (W / 2 + 0.003), 0.04 + (H - 0.07) / 2, sz * (D / 2 - 0.025), steel);
      }
      for (const sz of [-1, 1]) box(W + 0.16, 0.07, D / 2 + 0.01, 0, H - 0.035, sz * (D / 4 + 0.012), sz > 0 ? 0x5e4129 : 0x6f4d31);
      break;
    }
    case 'concrete': {
      // one cast mass: narrow at the floor, widening to a thick slab that juts out over the
      // front, with the lines of the board formwork across its face
      const conc = 0x8b8882, line = 0x5f5c57;
      shadowGap(W - 0.1, 0.3, -0.09);
      const zb = -0.27, zf0 = 0.08, zf1 = 0.4, y0 = 0.07, yk = H - 0.16;
      prism([[zb, y0], [zf0, y0], [zf1, yk], [zf1, H], [zb, H]], -W / 2 - 0.1, W / 2 + 0.1, conc);
      const rake = Math.atan2(zf1 - zf0, yk - y0);
      for (let k = 1; k <= 5; k++) {
        const y = y0 + (k / 6) * (yk - y0);
        const z = zf0 + (y - y0) * Math.tan(rake);
        const m = box(W + 0.2, 0.008, 0.006, 0, y, z + 0.003, line);
        m.rotation.x = -rake;
      }
      box(W + 0.2, 0.008, 0.006, 0, yk + 0.002, zf1 + 0.003, line); // the slab's lower edge
      break;
    }
    case 'thin': {
      // a single sheet of white steel, 10 mm thick, folded into a top and a leaning front,
      // standing on two wedge-shaped end plates. The front floats 5″ off the riser.
      const white = 0xe8e8ea, t = 0.01;
      for (const sx of [-1, 1]) {
        const x = sx * (W / 2 - t / 2);
        prism([[-0.27, 0], [-0.02, 0], [0.3, H], [-0.29, H]], x - t / 2, x + t / 2, white);
      }
      const y0 = 0.13, zf0 = -0.02 + 0.32 * y0, zf1 = 0.3;   // flush with the end plates' front edges
      prism([[zf0 - t, y0], [zf0, y0], [zf1, H - t], [zf1 - t, H - t]], -W / 2 + t, W / 2 - t, white);
      box(W, t, D, 0, H - t / 2, 0.005, white);
      break;
    }
    case 'fins': {
      // 31 white fins whose front edges trace a slow wave across the table, under a white top.
      // Projected on, the fins break the picture into slices that shift as you walk past.
      const white = 0xdedede, n = 31, t = 0.016;
      shadowGap(W - 0.1, D - 0.26, -0.06);
      const zb = -0.27, y0 = 0.07, y1 = H - 0.03;
      for (let k = 0; k < n; k++) {
        const u = k / (n - 1);
        const zf = 0.0 + 0.34 * (0.5 + 0.5 * Math.sin(u * Math.PI * 3 - Math.PI / 2));
        const x = -W / 2 + t / 2 + u * (W - t);
        prism([[zb, y0], [zf - 0.07, y0], [zf, y1], [zb, y1]], x - t / 2, x + t / 2, white);
      }
      box(W + 0.04, 0.03, D + 0.02, 0, H - 0.015, 0.01, white);
      break;
    }
    case 'sails': {
      // a black box wrapped by three white spandex triangles: one across the
      // front with its point pulled down to the riser in front, one down each end with its point
      // pulled out sideways. It reads as a white tent-shaped skirt; light and video land on it.
      const black = 0x121214;
      shadowGap(W - 0.1, D - 0.1);
      box(W - 0.06, H - 0.1, D - 0.06, 0, 0.07 + (H - 0.1) / 2, 0, black);  // a black inner box, so nothing shows through
      box(W, 0.03, D, 0, H - 0.015, 0, black);
      const top = H - 0.035;
      const tris = [
        [[-W / 2, top, D / 2], [W / 2, top, D / 2], [0, 0.015, D / 2 + 0.3]],
        [[-W / 2, top, -D / 2 + 0.02], [-W / 2, top, D / 2], [-W / 2 - 0.32, 0.015, 0.05]],
        [[W / 2, top, D / 2], [W / 2, top, -D / 2 + 0.02], [W / 2 + 0.32, 0.015, 0.05]],
      ];
      tris.forEach((c, k) => {
        const corners = c.map((p) => new THREE.Vector3(...p));
        const m = new THREE.Mesh(sailGeometry(corners), surfaceMaterial(shared, { albedo: 0xe9e9ee, twoSided: true, edgeGlow: 0.35 }));
        m.name = `booth sail ${k + 1}`;
        g.add(m);
        const centre = corners[0].clone().add(corners[1]).add(corners[2]).divideScalar(3);
        out.sails.push({ mesh: m, centre, id: `Booth sail ${k + 1}` });
      });
      break;
    }
    default: { // classic: a plain black box with a slightly wider top
      shadowGap(W - 0.1, D - 0.1);
      box(W, H - 0.105, D, 0, 0.07 + (H - 0.105) / 2, 0, 0x141416);
      box(W + 0.04, 0.035, D + 0.04, 0, H - 0.0175, 0, 0x1e1e22);
    }
  }
  // a plain black board across the back, riser to deck, so the DJ's legs never show through
  // gaps, under a floating front or between fins
  if (id !== 'classic') box(W - 0.02, H - 0.03, 0.018, 0, (H - 0.03) / 2, -D / 2 + 0.012, 0x0a0a0b);
  return out;
}
