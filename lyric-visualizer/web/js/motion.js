// Kinetic motion: each card lands at its own slight offset and angle instead of dead centre.
// Deterministic from the card id, and ported exactly to the bridge (render.py) and the plugin
// (Motion.h) so every output moves the same way. shared/motion_cases.json checks all three.

/** 32-bit integer hash -> [0, 1) */
export function rand01(seed) {
  let x = Math.imul(seed >>> 0, 2654435761) >>> 0;
  x = (x ^ (x >>> 13)) >>> 0;
  x = Math.imul(x, 1274126177) >>> 0;
  x = (x ^ (x >>> 16)) >>> 0;
  return x / 4294967296;
}

/**
 * motion: 'center' | 'kinetic'. Returns {scale, dx, dy, rot}: dx/dy as fractions of the text box
 * (positive = right/down), rot in radians (positive = clockwise on screen).
 */
export function cardMotion(id, layout, motion) {
  if (motion !== 'kinetic') return { scale: 1, dx: 0, dy: 0, rot: 0 };
  const n = Math.abs(Math.trunc(Number(id) || 0));
  const r1 = rand01(n * 3 + 1) * 2 - 1;
  const r2 = rand01(n * 3 + 2) * 2 - 1;
  const r3 = rand01(n * 3 + 3) * 2 - 1;
  const word = layout === 'word';
  const scale = word ? 0.8 : 0.92;
  const room = (1 - scale) / 2; // free space on each side once shrunk
  return { scale, dx: r1 * room * 0.9, dy: r2 * room * 0.9, rot: (r3 * (word ? 6 : 2.5) * Math.PI) / 180 };
}
