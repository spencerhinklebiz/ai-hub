// Shared helpers. Stage data is metres, z-up (x = audience right, y = upstage, z = up).
// three.js is y-up, so a stage point (x, y, z) becomes (x, z, -y).

import * as THREE from 'three';

export const FT = 0.3048;
export const EYE_HEIGHT = 69 * 0.0254; // 5'-9"
export const HFOV_DEG = 50;
export const BPM = 128;
export const BEAT = 60 / BPM;

// Named colours from the offline renderer (src/cues.py C + sails_render3.py additions).
export const NAMED = {
  white: '#fff4e6', amber: '#ffa23a', deepamber: '#ff7a1a', warmwhite: '#ffe2b8',
  blue: '#2f6bff', deepblue: '#1f3dff', purple: '#9a4dff', violet: '#c07bff', lavender: '#c9b8ff',
  ice: '#bcd4ff', red: '#ff2a2a', deepred: '#c40018',
  green: '#3dff7a', cyan: '#3ee8ff', gold: '#ffc75a', champagne: '#ffe9c4', magenta: '#ff3fb4',
};

// How strong a beam of each colour reads in haze, relative to white (offline renderer, from the Dec 1 research).
export const BEAM_STRENGTH = {
  white: 1.0, warmwhite: 1.0, ice: 0.95, amber: 0.92, deepamber: 0.82, lavender: 0.85, violet: 0.68, purple: 0.62,
  blue: 0.6, deepblue: 0.5, red: 0.6, deepred: 0.45, green: 0.95, cyan: 0.95, gold: 0.95, champagne: 0.98, magenta: 0.7,
};

export function toV3(p) {
  if (!p) return null;
  const [x, y, z] = Array.isArray(p) ? p : [p.x, p.y, p.z];
  return new THREE.Vector3(x, z ?? 0, -y);
}

// three.js vector back to stage coordinates
export function toStage(v) {
  return [v.x, -v.z, v.y];
}

export function colorOf(name, fallback = '#ffffff') {
  if (!name) return new THREE.Color(fallback);
  if (typeof name === 'string' && name.startsWith('#')) return new THREE.Color(name);
  return new THREE.Color(NAMED[name] || fallback);
}

// Perceived strength of a beam colour in haze: use the named table where we can, otherwise luminance.
export function beamStrength(color) {
  const l = 0.2126 * color.r + 0.7152 * color.g + 0.0722 * color.b;
  const m = Math.max(color.r, color.g, color.b, 1e-6);
  return THREE.MathUtils.clamp(0.42 + 0.6 * (l / m), 0.42, 1.0);
}

export function feetInches(m) {
  const totalIn = Math.round(m / 0.0254);
  const ft = Math.floor(totalIn / 12);
  const inch = totalIn % 12;
  return inch ? `${ft}′-${inch}″` : `${ft}′`;
}

export function easeInOut(u) {
  u = Math.min(1, Math.max(0, u));
  return u * u * (3 - 2 * u);
}

export function clamp01(v) {
  return Math.min(1, Math.max(0, v));
}

export function vFovFromH(hDeg, aspect) {
  return THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(THREE.MathUtils.degToRad(hDeg) / 2) / aspect));
}

export function el(tag, attrs = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'html') e.innerHTML = v;
    else if (v !== undefined && v !== null && v !== false) e.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined) e.append(c.nodeType ? c : document.createTextNode(String(c)));
  return e;
}
