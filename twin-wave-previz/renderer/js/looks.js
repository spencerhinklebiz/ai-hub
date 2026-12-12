// Built-in looks: a few ready-made lighting states to preview a stage without Lightkey running.
// A look doesn't light fixtures directly: it writes DMX for every fixture through the patch (same
// universes, addresses, profiles, pan/tilt inverts and offsets as Lightkey would use), and the rig
// reads it the way it reads Lightkey's. So what you see is what those channel values would do.
//
// While a look plays, DMX coming in from Lightkey is kept but not shown; stopping the look shows
// it again. Moving heads always move mirrored left and right and in unison (Spencer's rule).

import * as THREE from 'three';
import { wheelTarget } from './patch.js';

const C = (hex) => new THREE.Color(hex);
const COL = {
  amber: C('#ffa23a'), warm: C('#ffe2b8'), white: C('#ffffff'), magenta: C('#ff3fb4'), violet: C('#9a4dff'),
  deepblue: C('#1f3dff'), cyan: C('#3ee8ff'), red: C('#ff2a2a'), gold: C('#ffc75a'),
};
const BPM = 124;

// Each look: (fixture, ctx) -> { level 0..1, color THREE.Color, strobe false | Hz, aim null | { pan, elev } }
// aim: pan in degrees from the fixture's heading (toward the crowd), mirrored for fixtures on the
// left; elev in degrees above the horizon.
export const LOOKS = [
  {
    id: 'warm', label: 'Warm wash',
    note: 'Everything in warm amber and white; moving heads parked in a still fan over the crowd.',
    fx(f, c) {
      if (f.role === 'dj') return { level: 1, color: COL.warm };
      if (f.role === 'mover') return { level: 0.8, color: COL.warm, aim: { pan: 18 + 10 * f.rank, elev: 55 } };
      if (f.role === 'tube') return { level: 0.6, color: COL.amber };
      return { level: 0.9, color: f.role === 'flood' ? COL.warm : COL.amber };
    },
  },
  {
    id: 'fan', label: 'Mirrored fan',
    note: 'Magenta moving heads open and close in a mirrored fan; violet uplights, deep blue floods.',
    fx(f, c) {
      if (f.role === 'dj') return { level: 1, color: COL.warm };
      if (f.role === 'mover') {
        const open = 0.5 - 0.5 * Math.cos((c.beat / 8) * Math.PI * 2);   // opens and closes over 8 beats
        return { level: 1, color: COL.magenta, aim: { pan: (6 + 16 * f.rank) * open + 4, elev: 48 + 14 * open } };
      }
      if (f.role === 'flood') return { level: 0.8, color: COL.deepblue };
      if (f.role === 'tube') return { level: 0.7, color: COL.magenta };
      return { level: 1, color: COL.violet };
    },
  },
  {
    id: 'sweep', label: 'Crowd sweep', still: 2,
    note: 'Cyan moving heads sweep back and forth just over the crowd, mirrored; uplights pulse on the beat.',
    fx(f, c) {
      if (f.role === 'dj') return { level: 0.9, color: COL.warm };
      if (f.role === 'mover') {
        const s = Math.sin((c.beat / 16) * Math.PI * 2);                 // one sweep each way per 8 beats
        return { level: 1, color: COL.cyan, aim: { pan: 45 * s + 6 * f.rank, elev: 32 } };
      }
      const pulse = 0.35 + 0.65 * Math.exp(-6 * (c.beat % 1));
      if (f.role === 'tube') return { level: pulse, color: COL.cyan };
      if (f.role === 'flood') return { level: 0.35, color: COL.deepblue };
      return { level: pulse, color: COL.deepblue };
    },
  },
  {
    id: 'chase', label: 'Colour chase',
    note: 'Uplights, floods and tubes run a rainbow round the rig, one step a beat; moving heads straight up, slow.',
    fx(f, c) {
      if (f.role === 'dj') return { level: 0.9, color: COL.warm };
      const hue = ((f.angle / (Math.PI * 2)) + c.beat / 16) % 1;
      const col = new THREE.Color().setHSL((hue + 1) % 1, 1, 0.5);
      if (f.role === 'mover') return { level: 0.7, color: col, aim: { pan: 0, elev: 80 } };
      return { level: 1, color: col };
    },
  },
  {
    id: 'hit', label: 'Strobe hit', still: 12.5,
    note: 'A bar of white strobe on everything every four bars; deep blue uplights in between.',
    fx(f, c) {
      const bar = Math.floor(c.beat / 4) % 4;
      const hit = bar === 3;
      if (hit) {
        if (f.role === 'mover') return { level: 1, color: COL.white, strobe: 12, aim: { pan: 10 + 14 * f.rank, elev: 35 } };
        return { level: 1, color: COL.white, strobe: 12 };
      }
      if (f.role === 'uplight' || f.role === 'tube') return { level: 0.6, color: COL.deepblue };
      if (f.role === 'dj') return { level: 0.5, color: COL.warm };
      if (f.role === 'mover') return { level: 0, color: COL.white, aim: { pan: 10 + 14 * f.rank, elev: 35 } };
      return { level: 0, color: COL.white };
    },
  },
];

export function lookById(id) { return LOOKS.find((l) => l.id === id) || null; }

export class LookPlayer {
  constructor(app) {
    this.app = app;
    this.look = null;
    this.universes = {};
    this.time = 0;
  }

  play(id) { this.look = lookById(id); this.time = 0; this.still = false; this._roles = null; }
  // hold a look at its best moment, strobes held on (for the AR snapshot)
  freeze(id) { this.look = lookById(id); this.time = ((this.look?.still ?? 4) * 60) / BPM; this.still = true; this._roles = null; }
  stop() { this.look = null; }
  get active() { return !!this.look; }

  // Who each fixture is in the look: role, rank among the moving heads on its side (0 = nearest the
  // middle), its side, its heading toward the crowd, and its angle round the DJ (for chases).
  _assignRoles() {
    const app = this.app;
    const st = app.stage;
    const round = !!(st.crowd && st.crowd.round);
    const dj = app.cam.djHead.clone().setY(0);
    const out = new Map();
    const movers = app.rig.items.filter((it) => it.def.family === 'beam');
    const rank = (list) => list.sort((a, b) => Math.abs(a.pos.x) - Math.abs(b.pos.x) || a.pos.z - b.pos.z).forEach((it, i) => out.set(it, { rank: i }));
    rank(movers.filter((it) => it.pos.x < 0));
    rank(movers.filter((it) => it.pos.x >= 0));
    for (const it of app.rig.items) {
      const fam = it.def.family;
      const g = it.def.group || '';
      const role = fam === 'beam' ? 'mover' : /dj|riser/.test(g) || fam === 'par' ? 'dj'
        : fam === 'flood' ? 'flood' : fam === 'tube4' || fam === 'tube8' || it.tube ? 'tube'
          : fam === 'laser' ? 'laser' : 'uplight';
      const flat = it.pos.clone().setY(0).sub(dj);
      // heading: toward the crowd (downstage) on an end stage; outward from the DJ in the round
      const heading = round && flat.lengthSq() > 0.01 ? flat.clone().normalize() : new THREE.Vector3(0, 0, 1);
      out.set(it, {
        ...(out.get(it) || { rank: 0 }), role, side: it.pos.x < 0 ? -1 : 1, heading,
        angle: Math.atan2(flat.x, flat.z) + Math.PI,
      });
    }
    this._roles = out;
  }

  // The DMX for this moment (call once a frame while a look plays).
  update(dt) {
    if (!this.look) return null;
    this.time += dt;
    if (!this._roles || this._rolesFor !== this.app.rig.items) { this._assignRoles(); this._rolesFor = this.app.rig.items; }
    const ctx = { t: this.time, beat: (this.time * BPM) / 60, still: !!this.still };
    const U = {};
    for (const it of this.app.rig.items) {
      const f = this._roles.get(it);
      if (!f || f.role === 'laser') continue;
      const { entry, profile } = this.app.rig.profileOf(it);
      if (!entry || !profile) continue;
      const s = this.look.fx(f, ctx);
      if (this.still && s.strobe) s.strobe = false;
      writeFixture(U, entry, profile, it, f, s, this.time);
    }
    this.universes = U;
    return U;
  }
}

// ---- DMX encoding through a fixture's profile

function openShutter(p) {
  const r = (p.shutter || []).find((s) => s.mode === 'open');
  return r ? Math.round((r.from + r.to) / 2) : 255;
}
function strobeShutter(p, hz) {
  const r = (p.shutter || []).find((s) => s.mode === 'strobe' && s.hzTo > s.hzFrom);
  if (!r) return null;
  const u = THREE.MathUtils.clamp((hz - r.hzFrom) / (r.hzTo - r.hzFrom), 0, 1);
  return Math.round(r.from + u * (r.to - r.from));
}
function nearestWheel(p, col) {
  let best = 0, bestD = Infinity;
  for (let v = 0; v < 256; v++) {
    const w = wheelTarget(p, v);
    if (!w || w.spin) continue;
    const c = new THREE.Color(p.colorWheel[w.index].color);
    const d = (c.r - col.r) ** 2 + (c.g - col.g) ** 2 + (c.b - col.b) ** 2;
    if (d < bestD) { bestD = d; best = v; }
  }
  return best;
}

// pan/tilt values (16-bit) that point the head along `dir`, through the patch's invert and offset
export function panTiltFor(p, entry, dir) {
  const d = dir.clone().normalize();
  const tilt = THREE.MathUtils.radToDeg(Math.acos(THREE.MathUtils.clamp(d.y, -1, 1)));
  const pan = THREE.MathUtils.radToDeg(Math.atan2(d.x, d.z));
  const fit = (deg, range, inv, off) => {
    let r = deg - (off || 0);
    if (inv) r = -r;
    const v = (r / range + 0.5) * 65535;
    return v >= 0 && v <= 65535 ? Math.round(v) : null;
  };
  for (const [a, b] of [[pan, tilt], [pan + 180, -tilt], [pan - 180, -tilt], [pan + 360, tilt], [pan - 360, tilt]]) {
    const vp = fit(a, p.panRange, entry.panInvert, entry.panOffset);
    const vt = fit(b, p.tiltRange, entry.tiltInvert, entry.tiltOffset);
    if (vp !== null && vt !== null) return { pan: vp, tilt: vt };
  }
  return null;
}

function aimDir(f, aim) {
  const yaw = THREE.MathUtils.degToRad(aim.pan * f.side);   // mirrored: the left side turns the other way
  const el = THREE.MathUtils.degToRad(aim.elev);
  const h = f.heading.clone().applyAxisAngle(new THREE.Vector3(0, 1, 0), yaw);
  return new THREE.Vector3(h.x * Math.cos(el), Math.sin(el), h.z * Math.cos(el));
}

function writeFixture(U, entry, p, it, f, s, time) {
  const buf = (U[entry.universe] ||= new Uint8Array(512));
  const ch = p.channels;
  const hasRGB = ch.some((c) => ['red', 'green', 'blue', 'hue'].includes(c.type));
  const hasDimmer = ch.some((c) => c.type === 'dimmer');
  let level = THREE.MathUtils.clamp(s.level ?? 0, 0, 1);
  let shutter = openShutter(p);
  if (s.strobe) {
    const v = strobeShutter(p, s.strobe);
    if (v !== null) shutter = v;
    else if ((time * s.strobe) % 1 >= 0.18) level = 0;          // no strobe channel: flash the level
  }
  const col = s.color || COL.white;
  const pt = s.aim && ch.some((c) => c.type === 'pan') ? panTiltFor(p, entry, aimDir(f, s.aim)) : null;
  const rgbScale = hasDimmer ? 1 : level;                          // no dimmer: the colour carries the level
  let hsv = null;
  ch.forEach((c, i) => {
    let v = 0;
    switch (c.type) {
      case 'dimmer': v = level * 255; break;
      case 'red': v = col.r * 255 * rgbScale; break;
      case 'green': v = col.g * 255 * rgbScale; break;
      case 'blue': v = col.b * 255 * rgbScale; break;
      case 'hue': case 'saturation': {
        if (!hsv) hsv = toHsv(col);
        v = c.type === 'hue' ? hsv.h * 255 : hsv.s * 255;
        break;
      }
      case 'shutter': case 'strobe': v = shutter; break;
      case 'pan': v = pt ? pt.pan >> 8 : 128; break;
      case 'panFine': v = pt ? pt.pan & 255 : 0; break;
      case 'tilt': v = pt ? pt.tilt >> 8 : 128; break;
      case 'tiltFine': v = pt ? pt.tilt & 255 : 0; break;
      case 'colorWheel': v = hasRGB ? 0 : nearestWheel(p, col); break;
      case 'zoom': v = 60; break;
      default: v = 0;
    }
    buf[entry.address - 1 + i] = Math.max(0, Math.min(255, Math.round(v)));
  });
}

function toHsv(c) {
  const mx = Math.max(c.r, c.g, c.b), mn = Math.min(c.r, c.g, c.b), d = mx - mn;
  let h = 0;
  if (d > 0) {
    if (mx === c.r) h = ((c.g - c.b) / d + 6) % 6;
    else if (mx === c.g) h = (c.b - c.r) / d + 2;
    else h = (c.r - c.g) / d + 4;
  }
  return { h: h / 6, s: mx > 0 ? d / mx : 0 };
}
