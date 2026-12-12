// Fixture library (profiles) and patch (fixture -> profile, universe, address).
// Pure logic, no three.js, so it runs in Node tests too.

export const CHANNEL_TYPES = [
  'dimmer', 'red', 'green', 'blue', 'white', 'amber', 'uv',
  'pan', 'panFine', 'tilt', 'tiltFine', 'colorWheel', 'shutter', 'strobe', 'zoom', 'hue', 'saturation', 'ignore',
];
export const CATEGORIES = ['beam', 'spot', 'wash', 'uplight', 'tube'];

export class FixtureLibrary {
  constructor(builtin) {
    this.builtin = new Map((builtin?.profiles || []).map((p) => [p.id, { ...p, builtin: true }]));
    this.defaultsByKind = { ...(builtin?.defaultsByKind || {}) };
    this.user = new Map();
  }
  all() { return [...this.builtin.values(), ...this.user.values()]; }
  get(id) { return this.user.get(id) || this.builtin.get(id) || null; }
  upsert(p) {
    const clean = sanitiseProfile(p);
    this.user.set(clean.id, clean);
    return clean;
  }
  remove(id) { this.user.delete(id); }
  defaultFor(kind) {
    if (kind === 'MovingBeam') kind = '300Beam';
    if (kind === 'AirTube') kind = '4Tube';
    return this.defaultsByKind[kind] || 'generic-rgb-3ch';
  }
  userProfiles() { return [...this.user.values()]; }
  loadUser(list) { this.user.clear(); for (const p of list || []) this.upsert(p); }
}

export function sanitiseProfile(p) {
  if (!p || typeof p !== 'object') throw new Error('Not a profile.');
  if (!p.id || !p.name) throw new Error('A profile needs an id and a name.');
  if (!Array.isArray(p.channels) || !p.channels.length) throw new Error(`${p.name}: no channels.`);
  for (const c of p.channels) if (!CHANNEL_TYPES.includes(c.type)) throw new Error(`${p.name}: unknown channel type "${c.type}".`);
  const out = {
    id: String(p.id),
    name: String(p.name),
    category: CATEGORIES.includes(p.category) ? p.category : 'wash',
    verified: !!p.verified,
    source: p.source || '',
    watts: Number(p.watts) || 0,
    beamAngle: Number(p.beamAngle) || 25,
    panRange: Number(p.panRange) || 540,
    tiltRange: Number(p.tiltRange) || 270,
    zoomRange: Array.isArray(p.zoomRange) ? p.zoomRange.map(Number) : null,
    channels: p.channels.map((c) => ({ type: c.type, ...(c.label ? { label: String(c.label) } : {}) })),
    colorWheel: Array.isArray(p.colorWheel) ? p.colorWheel.map((s) => ({ from: +s.from, to: +s.to, color: String(s.color), name: s.name || '' })) : null,
    colorWheelSpin: p.colorWheelSpin ? { from: +p.colorWheelSpin.from, to: +p.colorWheelSpin.to } : null,
    shutter: Array.isArray(p.shutter) ? p.shutter.map((s) => ({ from: +s.from, to: +s.to, mode: s.mode, hzFrom: +s.hzFrom || 0, hzTo: +s.hzTo || 0 })) : null,
  };
  return out;
}

export class Patch {
  constructor() {
    // fixtureId -> { profile, universe, address, panInvert, tiltInvert, panOffset, tiltOffset,
    //                lk (the Lightkey fixture it follows), off (in no Lightkey patch: stays dark) }
    // `entries` is shared by every stage (a fixture keeps its address on every stage with that name).
    // `staged[stageKey]` holds one stage's own entries: used once a Lightkey show is imported, because
    // the same name (e.g. "Air tube 1") can be a different spot on different stages.
    this.entries = {};
    this.staged = {};
    this.scope = null; // the stage whose own entries get() and set() use; null = shared only
  }
  getFor(stageKey, id) { return (stageKey && this.staged[stageKey]?.[id]) || this.entries[id] || null; }
  get(id) { return this.getFor(this.scope, id); }
  // the entry only if it is live on DMX
  live(id) { const e = this.get(id); return e && !e.off ? e : null; }
  setFor(stageKey, id, entry) {
    const bucket = stageKey ? (this.staged[stageKey] ||= {}) : this.entries;
    bucket[id] = { panInvert: false, tiltInvert: false, panOffset: 0, tiltOffset: 0, ...this.getFor(stageKey, id), ...entry };
  }
  set(id, entry) { this.setFor(this.scope, id, entry); }
  remove(id) {
    if (this.scope && this.staged[this.scope]) delete this.staged[this.scope][id];
    else delete this.entries[id];
  }
  toJSON() { return this.entries; }
  stagedJSON() { return this.staged; }
  load(obj, staged = {}) {
    this.entries = {};
    for (const [k, v] of Object.entries(obj || {})) this.setFor(null, k, v);
    this.staged = structuredClone(staged || {});
  }
  // every entry, shared and per stage: [stageKey|null, id, entry]
  *all() {
    for (const [id, e] of Object.entries(this.entries)) yield [null, id, e];
    for (const [k, b] of Object.entries(this.staged)) for (const [id, e] of Object.entries(b)) yield [k, id, e];
  }

  // Give every unpatched fixture a profile and the next free address. Fixtures are taken in a
  // stable order (beams, floods, pars, tubes, uplights) so the same stage always patches the same way.
  autoPatch(fixtures, library, { universe = 1 } = {}) {
    const order = ['beam', 'flood', 'par', 'tube8', 'tube4', 'airTube', 'uplight', 'bigUplight', 'laser', 'other'];
    const todo = fixtures.filter((f) => !this.get(f.id))
      .sort((a, b) => order.indexOf(a.family) - order.indexOf(b.family) || a.id.localeCompare(b.id, undefined, { numeric: true }));
    let u = universe, addr = this.nextFree(u, library);
    const done = [];
    for (const f of todo) {
      const profileId = library.defaultFor(f.kind);
      const n = library.get(profileId)?.channels.length || 1;
      if (addr + n - 1 > 512) { u++; addr = this.nextFree(u, library); }
      this.set(f.id, { profile: profileId, universe: u, address: addr, auto: true });
      done.push(f.id);
      addr += n;
    }
    return done;
  }

  nextFree(universe, library) {
    let end = 0;
    for (const e of Object.values(this.entries)) {
      if (e.off || e.universe !== universe) continue;
      const n = library.get(e.profile)?.channels.length || 1;
      end = Math.max(end, e.address + n - 1);
    }
    return end + 1;
  }

  // Overlapping addresses among the fixtures of one stage.
  conflicts(fixtureIds, library) {
    const used = new Map();
    const out = new Set();
    for (const id of fixtureIds) {
      const e = this.get(id);
      if (!e || e.off) continue;
      const n = library.get(e.profile)?.channels.length || 1;
      for (let c = e.address; c < e.address + n; c++) {
        const k = `${e.universe}:${c}`;
        if (used.has(k)) { out.add(id); out.add(used.get(k)); } else used.set(k, id);
      }
      if (e.address < 1 || e.address + n - 1 > 512) out.add(id);
    }
    return out;
  }

  universes(fixtureIds) {
    const s = new Set();
    for (const id of fixtureIds) { const e = this.get(id); if (e && !e.off) s.add(e.universe); }
    return [...s].sort((a, b) => a - b);
  }
}

// ---- DMX decode: raw channel values -> fixture control state (0..1 values, angles in degrees)

export function readChannels(entry, profile, universes) {
  const buf = universes[entry.universe];
  const vals = new Array(profile.channels.length).fill(0);
  if (!buf) return { vals, live: false };
  for (let i = 0; i < vals.length; i++) vals[i] = buf[entry.address - 1 + i] ?? 0;
  return { vals, live: true };
}

export function decode(profile, entry, vals) {
  const out = { dimmer: null, rgb: null, wheel: null, shutter: null, pan: null, tilt: null, zoom: null };
  let r = 0, g = 0, b = 0, hasRGB = false, pan = null, panF = 0, tilt = null, tiltF = 0, hue = null, sat = 1;
  profile.channels.forEach((c, i) => {
    const v = vals[i];
    switch (c.type) {
      case 'dimmer': out.dimmer = v / 255; break;
      case 'red': r += v / 255; hasRGB = true; break;
      case 'green': g += v / 255; hasRGB = true; break;
      case 'blue': b += v / 255; hasRGB = true; break;
      case 'white': r += v / 255; g += v / 255; b += v / 255; hasRGB = true; break;
      case 'amber': r += v / 255; g += 0.62 * v / 255; hasRGB = true; break;
      case 'uv': r += 0.3 * v / 255; b += 0.85 * v / 255; hasRGB = true; break;
      case 'pan': pan = v; break;
      case 'panFine': panF = v; break;
      case 'tilt': tilt = v; break;
      case 'tiltFine': tiltF = v; break;
      case 'colorWheel': out.wheel = v; break;
      case 'shutter': case 'strobe': out.shutter = v; break;
      case 'zoom': out.zoom = v / 255; break;
      case 'hue': hue = v / 255; break;
      case 'saturation': sat = v / 255; break;
      default: break;
    }
  });
  if (hue !== null) {
    // hue + saturation channels (e.g. the Laysion tubes): full-brightness colour, dimmer sets the level
    const [hr, hg, hb] = hsvToRgb(hue, sat, 1);
    r += hr; g += hg; b += hb; hasRGB = true;
  }
  if (hasRGB) out.rgb = [r, g, b];
  if (pan !== null) {
    const p = (pan * 256 + panF) / 65535;
    let deg = (p - 0.5) * profile.panRange;
    if (entry.panInvert) deg = -deg;
    out.pan = deg + (entry.panOffset || 0);
  }
  if (tilt !== null) {
    const t = (tilt * 256 + tiltF) / 65535;
    let deg = (t - 0.5) * profile.tiltRange;
    if (entry.tiltInvert) deg = -deg;
    out.tilt = deg + (entry.tiltOffset || 0);
  }
  return out;
}

export function hsvToRgb(h, s, v) {
  const i = Math.floor(h * 6) % 6, f = h * 6 - Math.floor(h * 6);
  const p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s);
  return [[v, t, p], [q, v, p], [p, v, t], [p, q, v], [t, p, v], [v, p, q]][i];
}

export function shutterState(profile, value, time) {
  if (value === null || value === undefined) return 1;
  const ranges = profile.shutter;
  if (!ranges) return 1;
  const r = ranges.find((s) => value >= s.from && value <= s.to);
  if (!r || r.mode === 'open') return 1;
  if (r.mode === 'closed') return 0;
  const u = (value - r.from) / Math.max(1, r.to - r.from);
  const hz = r.hzFrom + (r.hzTo - r.hzFrom) * u;
  return (time * hz) % 1 < 0.18 ? 1 : 0; // short flash each cycle
}

// Wheel slot for a DMX value: { index, spin } (spin = slots per second when in the spin range).
export function wheelTarget(profile, value) {
  const slots = profile.colorWheel || [];
  if (!slots.length) return null;
  const sp = profile.colorWheelSpin;
  if (sp && value >= sp.from && value <= sp.to) {
    const u = (value - sp.from) / Math.max(1, sp.to - sp.from);
    return { index: null, spin: 0.5 + 6 * u };
  }
  let best = 0, bestD = Infinity;
  slots.forEach((s, i) => {
    const d = value < s.from ? s.from - value : value > s.to ? value - s.to : 0;
    if (d < bestD) { bestD = d; best = i; }
  });
  return { index: best, spin: 0 };
}

// Colour power rule (Spencer's estimate): one LED colour ~1/3 of full, two ~2/3, white or three = full;
// colour-wheel beams draw full when on.
export function powerEstimate(profile, state) {
  if (!profile.watts) return 0;
  if (profile.colorWheel) return state.intensity > 0.01 ? profile.watts : 0;
  if (state.intensity <= 0.001) return 0;
  const [r, g, b] = state.rgbRaw || [1, 1, 1];
  const n = [r, g, b].filter((v) => v > 0.02).length;
  const frac = state.whiteOn || n >= 3 ? 1 : n / 3;
  return profile.watts * frac * Math.min(1, state.dimmerRaw ?? 1);
}
