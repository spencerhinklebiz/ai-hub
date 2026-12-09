// DJ tables. Every design keeps the same working size: a deck at about 1 m (39″)
// above the riser, about 6′ wide and 2′ deep, centred where the booth always stood.
// Built with the stage's surface material, so your fixtures light them.
//
// Local axes (three.js): x across, y up from the riser top, z toward the crowd.
// The front face is at z = +D/2.

import * as THREE from 'three';
import { surfaceMaterial, ensureEdge } from './surfaces.js';

export const BOOTHS = [
  { id: 'classic', label: 'Classic black box' },
  { id: 'wood', label: 'Simple wood' },
  { id: 'rustic', label: 'Rustic plank trestle' },
  { id: 'concrete', label: 'Brutalist concrete' },
  { id: 'thin', label: 'Ultra-thin steel and glass' },
  { id: 'fins', label: 'Sculpted fin wall' },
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
  const box = (w, h, d, x, y, z, hex, opts) => {
    const m = new THREE.Mesh(ensureEdge(new THREE.BoxGeometry(w, h, d)), mat(hex, opts));
    m.position.set(x, y, z);
    g.add(m);
    out.solids.push(m);
    return m;
  };
  const rod = (a, b, r, hex) => {
    const A = new THREE.Vector3(...a), B = new THREE.Vector3(...b);
    const m = new THREE.Mesh(ensureEdge(new THREE.CylinderGeometry(r, r, A.distanceTo(B), 8)), mat(hex));
    m.position.copy(A).add(B).multiplyScalar(0.5);
    m.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), B.clone().sub(A).normalize());
    g.add(m);
    out.solids.push(m);
    return m;
  };

  switch (id) {
    case 'wood': {
      // birch slab on four square legs, a slatted front and a low shelf for the bags
      const oak = 0xb48a58;
      box(W + 0.1, 0.045, D + 0.1, 0, H - 0.022, 0, oak);
      for (const sx of [-1, 1]) for (const sz of [-1, 1]) box(0.06, H - 0.045, 0.06, sx * (W / 2 - 0.05), (H - 0.045) / 2, sz * (D / 2 - 0.05), oak);
      box(W - 0.1, 0.025, D - 0.1, 0, 0.18, 0, oak);
      for (let k = 0; k < 9; k++) box(0.12, H - 0.2, 0.02, -W / 2 + 0.14 + k * ((W - 0.28) / 8), 0.55, D / 2 - 0.01, k % 2 ? 0x9c7648 : oak);
      break;
    }
    case 'rustic': {
      // reclaimed planks with gaps, A-frame trestles, a front of uneven boards
      const tones = [0x6b4a2e, 0x7a5434, 0x5c3f27, 0x80593a, 0x674528];
      for (let k = 0; k < 5; k++) box(W + 0.25, 0.05, D / 5 - 0.012, (k % 2 ? 0.03 : -0.03), H - 0.025, -D / 2 + (k + 0.5) * (D / 5), tones[k]);
      for (const sx of [-1, 1]) {
        const x = sx * (W / 2 - 0.15);
        for (const s of [-1, 1]) rod([x, 0, s * 0.32], [x, H - 0.05, s * 0.04], 0.04, 0x4d3420);
        box(0.06, 0.06, 0.55, x, 0.35, 0, 0x4d3420);
      }
      for (let k = 0; k < 11; k++) {
        const h = H - 0.08 - ((k * 37) % 7) * 0.025;
        box(0.155, h, 0.03, -W / 2 + 0.09 + k * 0.165, h / 2, D / 2 + 0.03, tones[(k * 3) % 5]);
      }
      box(0.42, 0.32, 0.32, W / 2 + 0.35, 0.16, 0.1, 0x5c3f27); // a crate beside it
      break;
    }
    case 'concrete': {
      // a heavy monolith with a slab cantilevered past one end
      const conc = 0x7f7c76, dark = 0x5e5c58;
      // (kept forward of the DJ: the back face stays 19 cm in front of them)
      box(1.15, H - 0.12, D, -0.34, (H - 0.12) / 2, 0.05, conc);
      box(W + 0.55, 0.12, D + 0.1, 0.2, H - 0.06, 0.05, conc);
      box(0.24, 0.55, D - 0.1, 0.98, 0.275, 0.05, dark);  // a short block under the free end
      box(1.15, 0.02, 0.02, -0.34, 0.42, 0.05 + D / 2 + 0.005, 0x45433f); // a formwork seam
      break;
    }
    case 'thin': {
      // hairline steel legs, a thin glass top and one cross wire: almost nothing there
      const steel = 0x9aa0a8;
      for (const sx of [-1, 1]) for (const sz of [-1, 1]) rod([sx * (W / 2 - 0.03), 0, sz * (D / 2 - 0.03)], [sx * (W / 2 - 0.03), H - 0.012, sz * (D / 2 - 0.03)], 0.009, steel);
      for (const sz of [-1, 1]) rod([-(W / 2 - 0.03), H - 0.02, sz * (D / 2 - 0.03)], [W / 2 - 0.03, H - 0.02, sz * (D / 2 - 0.03)], 0.007, steel);
      rod([-(W / 2 - 0.03), 0.12, D / 2 - 0.03], [W / 2 - 0.03, H - 0.05, D / 2 - 0.03], 0.004, steel);
      const glass = new THREE.Mesh(ensureEdge(new THREE.BoxGeometry(W, 0.012, D)), mat(0xa8c4cc, { opacity: 0.22 }));
      glass.position.set(0, H - 0.006, 0);
      g.add(glass);
      break;
    }
    case 'fins': {
      // 17 plywood fins whose depth swells and narrows across the front, under a thin top
      const ply = 0xc9a777;
      const n = 17;
      for (let k = 0; k < n; k++) {
        const u = k / (n - 1);
        const depth = 0.3 + 0.35 * (0.5 + 0.5 * Math.cos((u - 0.5) * Math.PI * 2.2));
        box(0.018, H - 0.04, depth, -W / 2 + u * W, (H - 0.04) / 2, D / 2 - depth / 2 + 0.12, ply);
      }
      box(W + 0.06, 0.03, D, 0, H - 0.015, 0, 0x2a2622);
      break;
    }
    case 'sails': {
      // a thin black frame whose front is three white spandex triangles, apex down, up, down,
      // each pulled to the frame's corners; your uplights and projectors light them
      const black = 0x111114;
      for (const sx of [-1, 1]) for (const sz of [-1, 1]) rod([sx * W / 2, 0, sz * (D / 2 - 0.02)], [sx * W / 2, H, sz * (D / 2 - 0.02)], 0.014, black);
      for (const sz of [-1, 1]) rod([-W / 2, H, sz * (D / 2 - 0.02)], [W / 2, H, sz * (D / 2 - 0.02)], 0.014, black);
      rod([-W / 2, 0.04, D / 2 - 0.02], [W / 2, 0.04, D / 2 - 0.02], 0.014, black);
      box(W, 0.025, D, 0, H - 0.012, 0, 0x1a1a1e);
      const z = D / 2 + 0.03, t = W / 3;
      const tris = [
        [[-W / 2, H - 0.04, z], [-W / 2 + t, H - 0.04, z], [-W / 2 + t / 2, 0.06, z]],
        [[-W / 2 + t / 2, 0.06, z + 0.04], [W / 2 - t / 2, 0.06, z + 0.04], [0, H - 0.06, z + 0.04]],
        [[W / 2 - t, H - 0.04, z], [W / 2, H - 0.04, z], [W / 2 - t / 2, 0.06, z]],
      ];
      tris.forEach((c, k) => {
        const corners = c.map((p) => new THREE.Vector3(...p));
        const m = new THREE.Mesh(sailGeometry(corners), surfaceMaterial(shared, { albedo: 0xe9e9ee, twoSided: true, edgeGlow: 0.55 }));
        m.name = `booth sail ${k + 1}`;
        g.add(m);
        const centre = corners[0].clone().add(corners[1]).add(corners[2]).divideScalar(3);
        out.sails.push({ mesh: m, centre, id: `Booth sail ${k + 1}` });
      });
      break;
    }
    default: // classic
      box(W, H, D, 0, H / 2, 0, 0x060607);
  }
  return out;
}
