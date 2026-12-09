// Lightkey import. Reads either file Lightkey gives:
//  - the show file (.lightkeyproj): an Apple binary property list written by NSKeyedArchiver.
//    It holds every fixture's universe, address, mode, and the fixture profiles themselves
//    (the real channel layout), so the previz decodes exactly what Lightkey sends.
//  - the fixture export (.tsv or .csv): universe, address, model, mode, channel count, short name.
//    No channel layouts, so fixture types not already known use drafts, marked unverified.
// Lightkey's own 2D stage layout is deliberately not used: Spencer arranges it for chases,
// not to match the real rig.
//
// Pure logic (no three.js, no DOM), so it runs in the Node tests.

// ---------------- binary property list ----------------

export class UID {
  constructor(n) { this.uid = n; }
}

export function parseBplist(bytes) {
  const u8 = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  const magic = String.fromCharCode(...u8.subarray(0, 8));
  if (!magic.startsWith('bplist0')) throw new Error('Not a binary property list.');
  const T = u8.length - 32;
  const offSize = u8[T + 6], refSize = u8[T + 7];
  const num = Number(dv.getBigUint64(T + 8)), top = Number(dv.getBigUint64(T + 16)), tableAt = Number(dv.getBigUint64(T + 24));
  const uint = (at, n) => { let v = 0; for (let i = 0; i < n; i++) v = v * 256 + u8[at + i]; return v; };
  const offsets = new Array(num);
  for (let i = 0; i < num; i++) offsets[i] = uint(tableAt + i * offSize, offSize);
  const cache = new Map();

  const lengthAt = (at, info) => {
    if (info !== 0xf) return [info, at + 1];
    const m = u8[at + 1];
    const n = 1 << (m & 0xf);
    return [uint(at + 2, n), at + 2 + n];
  };

  const read = (ref) => {
    if (cache.has(ref)) return cache.get(ref);
    const at = offsets[ref];
    const marker = u8[at];
    const type = marker >> 4, info = marker & 0xf;
    let v;
    switch (type) {
      case 0x0: v = info === 0x8 ? false : info === 0x9 ? true : null; break;
      case 0x1: {
        const n = 1 << info;
        if (n === 8) v = Number(dv.getBigInt64(at + 1));
        else if (n === 16) v = Number(dv.getBigInt64(at + 9));
        else v = uint(at + 1, n);
        break;
      }
      case 0x2: v = info === 2 ? dv.getFloat32(at + 1) : dv.getFloat64(at + 1); break;
      case 0x3: v = new Date((dv.getFloat64(at + 1) + 978307200) * 1000); break;
      case 0x4: { const [n, s] = lengthAt(at, info); v = u8.slice(s, s + n); break; }
      case 0x5: { const [n, s] = lengthAt(at, info); v = String.fromCharCode(...u8.subarray(s, s + n)); break; }
      case 0x6: {
        const [n, s] = lengthAt(at, info);
        let str = '';
        for (let i = 0; i < n; i++) str += String.fromCharCode(dv.getUint16(s + i * 2));
        v = str;
        break;
      }
      case 0x8: v = new UID(uint(at + 1, info + 1)); break;
      case 0xa: case 0xc: {
        const [n, s] = lengthAt(at, info);
        v = [];
        cache.set(ref, v);
        for (let i = 0; i < n; i++) v.push(read(uint(s + i * refSize, refSize)));
        return v;
      }
      case 0xd: {
        const [n, s] = lengthAt(at, info);
        v = {};
        cache.set(ref, v);
        for (let i = 0; i < n; i++) {
          const k = read(uint(s + i * refSize, refSize));
          v[String(k)] = read(uint(s + (n + i) * refSize, refSize));
        }
        return v;
      }
      default: throw new Error(`Unsupported property-list object (type ${type}).`);
    }
    cache.set(ref, v);
    return v;
  };
  return read(top);
}

// NSKeyedArchiver → plain objects. Arrays, sets and dictionaries become arrays and objects,
// strings and UUIDs become strings, and every other archived class becomes an object with _cls.
export function unarchive(plist) {
  if (!plist || plist.$archiver !== 'NSKeyedArchiver' || !Array.isArray(plist.$objects)) throw new Error('Not an NSKeyedArchiver file.');
  const objs = plist.$objects;
  const memo = new Map();
  const res = (x) => {
    if (x instanceof UID) {
      if (x.uid === 0) return null;
      if (memo.has(x.uid)) return memo.get(x.uid);
      const o = objs[x.uid];
      if (o && typeof o === 'object' && !Array.isArray(o) && !(o instanceof Uint8Array) && o.$class) {
        const cls = objs[o.$class.uid]?.$classname;
        if (['NSArray', 'NSMutableArray', 'NSSet', 'NSMutableSet', 'NSOrderedSet', 'NSMutableOrderedSet'].includes(cls)) {
          const arr = [];
          memo.set(x.uid, arr);
          for (const v of o['NS.objects'] || []) arr.push(res(v));
          return arr;
        }
        if (cls === 'NSDictionary' || cls === 'NSMutableDictionary') {
          const d = {};
          memo.set(x.uid, d);
          (o['NS.keys'] || []).forEach((k, i) => { d[String(res(k))] = res(o['NS.objects'][i]); });
          return d;
        }
        if (cls === 'NSString' || cls === 'NSMutableString') { memo.set(x.uid, o['NS.string']); return o['NS.string']; }
        if (cls === 'NSUUID') { const s = hex(o['NS.uuidbytes']); memo.set(x.uid, s); return s; }
        if (cls === 'NSData' || cls === 'NSMutableData') { memo.set(x.uid, o['NS.data']); return o['NS.data']; }
        const out = { _cls: cls };
        memo.set(x.uid, out);
        for (const [k, v] of Object.entries(o)) if (k !== '$class') out[k] = res(v);
        return out;
      }
      const v = res(o);
      memo.set(x.uid, v);
      return v;
    }
    if (Array.isArray(x)) return x.map(res);
    return x;
  };
  const top = {};
  for (const [k, v] of Object.entries(plist.$top)) top[k] = res(v);
  return top;
}

function hex(b) { return b instanceof Uint8Array ? [...b].map((x) => x.toString(16).padStart(2, '0')).join('') : String(b); }

// ---------------- Lightkey → previz profiles ----------------

export function slug(s) { return String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''); }

export function profileIdFor(manufacturer, model, mode) {
  return `lk-${slug(manufacturer)}-${slug(model)}-${slug(mode)}`;
}

const byte = (v) => (v < 0 ? v + 256 : v); // Lightkey stores DMX values as signed bytes (-1 = 255)

function rangeOf(setting) {
  const r = setting?.$0 || {};
  const from = byte(Number(r.$0 ?? 0));
  const to = byte(Number(r.$1 ?? -1));
  return [from, to];
}

const COLOR = { Red: 'red', Green: 'green', Blue: 'blue', White: 'white', CoolWhite: 'white', WarmWhite: 'white', NeutralWhite: 'white', Amber: 'amber', UV: 'uv', Ultraviolet: 'uv' };

// One Lightkey capability → { type, label, extra } for our channel list.
function channelFromCapability(cap) {
  const cls = (cap._cls || '').replace(/^LX/, '').replace(/Capability$/, '');
  const name = cap.customName || cls;
  const params = cap.settings?.[0]?.params || {};
  switch (cls) {
    case 'Intensity': return { type: 'dimmer', label: 'Intensity' };
    case 'IntensityFine': return { type: 'ignore', label: 'Intensity fine' };
    case 'ColorComponent': {
      const c = params.componentName;
      return COLOR[c] ? { type: COLOR[c], label: c } : { type: 'ignore', label: `${c} (not drawn)` };
    }
    case 'Pan': return { type: 'pan', label: 'Pan' };
    case 'PanFine': return { type: 'panFine', label: 'Pan fine' };
    case 'Tilt': return { type: 'tilt', label: 'Tilt' };
    case 'TiltFine': return { type: 'tiltFine', label: 'Tilt fine' };
    case 'Zoom': return { type: 'zoom', label: 'Zoom', zoomRange: [Number(params.minAngle) || 0, Number(params.maxAngle) || 0] };
    case 'ShutterStrobe': {
      // Lightkey modes, read from the profiles in Spencer's show (inferred, not documented):
      // 0 closed, 1 open, 2 and up strobe/pulse variants.
      const shutter = (cap.settings || []).map((s) => {
        const [from, to] = rangeOf(s);
        const m = Number(s.params?.mode ?? 1);
        return m === 0 ? { from, to, mode: 'closed' } : m === 1 ? { from, to, mode: 'open' } : { from, to, mode: 'strobe', hzFrom: 1, hzTo: 20 };
      });
      return { type: 'shutter', label: 'Shutter / strobe', shutter };
    }
    case 'Custom': {
      const continuous = !!params.continuous;
      // e.g. the Laysion tube's "Color" and "Saturation" channels (inferred to be hue and saturation)
      if (continuous && /^(colou?r|hue)$/i.test(name)) return { type: 'hue', label: name };
      if (continuous && /^saturation$/i.test(name)) return { type: 'saturation', label: name };
      return { type: 'ignore', label: name };
    }
    default: return { type: 'ignore', label: name };
  }
}

// A Lightkey profile and mode (personality) → a previz fixture type.
export function profileFromLightkey(lx, personalityIndex, { source = 'Lightkey', family = null, fallback = null } = {}) {
  const per = lx.personalities?.[personalityIndex];
  if (!per) throw new Error(`${lx.manufacturer} ${lx.name}: mode ${personalityIndex + 1} is missing.`);
  const mode = per.customName || `Mode ${personalityIndex + 1}`;
  const n = Number(per.footprint) || Math.max(0, ...(per.capabilities || []).map((c) => c.channel + 1));
  const channels = Array.from({ length: n }, () => ({ type: 'ignore', label: 'unused' }));
  let shutter = null, zoomRange = null;
  for (const cap of per.capabilities || []) {
    if (cap.channel < 0 || cap.channel >= n) continue;
    if (cap.condition) continue; // conditional channel meanings are not modelled
    const ch = channelFromCapability(cap);
    channels[cap.channel] = { type: ch.type, label: ch.label };
    if (ch.shutter) shutter = ch.shutter;
    if (ch.zoomRange) zoomRange = ch.zoomRange;
  }
  const hasPan = channels.some((c) => c.type === 'pan');
  const fam = family || (hasPan ? 'beam' : null);
  const category = hasPan ? 'beam' : { flood: 'wash', par: 'wash', uplight: 'uplight', bigUplight: 'uplight', tube4: 'tube', tube8: 'tube', airTube: 'tube' }[fam] || 'wash';
  const beamAngle = Number(lx.beamSpread) > 0 ? Number(lx.beamSpread) : zoomRange?.[0] || fallback?.beamAngle || 25;
  return {
    id: profileIdFor(lx.manufacturer, lx.name, mode),
    name: `${lx.manufacturer} ${lx.name} · ${mode} (${n} ch)`,
    category,
    verified: true,
    source: `${source}. Channel layout from Lightkey; wattage and beam angle${Number(lx.beamSpread) > 0 ? ' (beam angle from Lightkey)' : ''} from the draft type.`,
    watts: fallback?.watts || 0,
    beamAngle,
    panRange: Number(lx.panRange) || fallback?.panRange || 540,
    tiltRange: Number(lx.tiltRange) || fallback?.tiltRange || 270,
    zoomRange,
    channels,
    shutter,
    colorWheel: null,
    colorWheelSpin: null,
  };
}

// ---------------- reading the two files ----------------

// .lightkeyproj → { fixtures, lxProfiles }
export function readLightkeyProject(bytes) {
  const top = unarchive(parseBplist(bytes));
  const lxProfiles = new Map((top.fixtureProfiles || []).map((p) => [p.UUID, p]));
  const fixtures = [];
  for (const u of top.universes || []) {
    for (const f of u.fixtures || []) {
      if (!f || typeof f !== 'object') continue;
      const lx = lxProfiles.get(f.fixtureProfileUUID);
      const pi = Number(f.personalityIndex) || 0;
      const per = lx?.personalities?.[pi];
      fixtures.push({
        name: f.shortName || `Fixture ${fixtures.length + 1}`,
        universe: Number(u.index) || 1,
        address: (Number(f.address) || 0) + 1, // Lightkey stores channel 1 as 0
        manufacturer: lx?.manufacturer || '',
        model: lx?.name || '',
        mode: per?.customName || `Mode ${pi + 1}`,
        channels: Number(per?.footprint) || 0,
        lxProfileUUID: f.fixtureProfileUUID,
        personalityIndex: pi,
      });
    }
  }
  if (!fixtures.length) throw new Error('No patched fixtures in this Lightkey file.');
  return { fixtures, lxProfiles };
}

// Lightkey's TSV/CSV fixture export → { fixtures }
export function readLightkeyTable(text) {
  const lines = text.replace(/^﻿/, '').split(/\r?\n/).filter((l) => l.trim());
  if (lines.length < 2) throw new Error('This file has no fixtures.');
  const delim = lines[0].includes('\t') ? '\t' : ',';
  const split = (l) => (delim === '\t' ? l.split('\t') : csvSplit(l)).map((s) => s.trim());
  const head = split(lines[0]).map((h) => h.toLowerCase());
  const col = (name) => head.indexOf(name);
  const need = ['universe', 'address', 'model'];
  for (const n of need) if (col(n) < 0) throw new Error(`The file has no "${n}" column. Is it Lightkey's fixture export?`);
  const fixtures = [];
  for (const l of lines.slice(1)) {
    const c = split(l);
    const get = (n) => (col(n) >= 0 ? c[col(n)] || '' : '');
    const count = Math.max(1, parseInt(get('count'), 10) || 1);
    const channels = parseInt(get('channels'), 10) || 0;
    const base = get('short name') || get('name') || `${get('model')} ${fixtures.length + 1}`;
    for (let k = 0; k < count; k++) {
      fixtures.push({
        name: count > 1 ? `${base} ${k + 1}` : base,
        universe: parseInt(get('universe'), 10) || 1,
        address: (parseInt(get('address'), 10) || 1) + k * channels,
        manufacturer: get('manufacturer'),
        model: get('model'),
        mode: get('mode') || 'Mode 1',
        channels,
      });
    }
  }
  return { fixtures };
}

function csvSplit(line) {
  const out = [];
  let cur = '', q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (q) { if (ch === '"' && line[i + 1] === '"') { cur += '"'; i++; } else if (ch === '"') q = false; else cur += ch; }
    else if (ch === '"') q = true;
    else if (ch === ',') { out.push(cur); cur = ''; }
    else cur += ch;
  }
  out.push(cur);
  return out;
}

// ---------------- which kind of previz fixture is it ----------------

export const FAMILY_LABEL = {
  beam: 'Moving beam', flood: 'Flood', par: 'Par', uplight: 'Uplight', bigUplight: 'Big uplight',
  tube4: 'Tube 4′', tube8: 'Tube 8′', airTube: 'Air tube', laser: 'Laser', other: 'Other',
};
export const KIND_FOR_FAMILY = { beam: '300Beam', flood: '440Flood', par: '32Par', uplight: '3BAT', bigUplight: '9BAT', tube4: '4Tube', tube8: '8Tube', airTube: 'AirTube', laser: 'Lazer', other: 'Other' };

// From the name and model (Spencer's short names: MH, FL, 4TB, 8TB, 3PK, 9PK) and the profile.
export function guessFamily(f, profile = null) {
  if (profile && profile.channels.some((c) => c.type === 'pan')) return 'beam';
  const s = `${f.name} ${f.manufacturer} ${f.model}`.toLowerCase();
  if (/tube|\dtb\d/.test(s)) return /(^|[^0-9])8\s*(tb|tube|ft|′|')/.test(s) ? 'tube8' : 'tube4';
  if (/flood|blinder|cineg/.test(s)) return 'flood';
  if (/big\s*9|9pk|9bat/.test(s)) return 'bigUplight';
  if (/rechargeable|battery|3pk|3bat|uplight/.test(s)) return 'uplight';
  if (/laser|lazer/.test(s)) return 'laser';
  if (/(^|\s)mh\d|moving|mover|beam|spot|move/.test(s)) return 'beam';
  if (/par/.test(s)) return 'par';
  if (/wash/.test(s)) return 'flood';
  return 'other';
}

// Lightkey fixture families that can drive each previz family, best first.
const CAN_DRIVE = {
  beam: ['beam'], flood: ['flood'], par: ['par', 'uplight'], uplight: ['uplight', 'par'], bigUplight: ['bigUplight'],
  tube4: ['tube4'], tube8: ['tube8'], airTube: ['tube4', 'tube8'], laser: ['laser'], other: [],
};

const natural = (a, b) => a.localeCompare(b, undefined, { numeric: true });

// Pair a stage's fixtures with Lightkey fixtures: by family, in order (stage design order and
// Lightkey name order). `fixed` holds pairings to keep (stage id → Lightkey name); `reserved`
// names are not handed out (e.g. Lightkey fixtures placed on this stage by hand).
// Returns { assign: Map(stageId → lkName), unusedLk: [names], unmatched: [stage ids] }.
export function matchToStage(lkFixtures, stageFixtures, fixed = new Map(), reserved = new Set()) {
  const assign = new Map();
  const used = new Set(reserved);
  const lkByName = new Map(lkFixtures.map((f) => [f.name, f]));
  for (const [id, name] of fixed) {
    if (stageFixtures.some((f) => f.id === id) && lkByName.has(name) && !used.has(name)) { assign.set(id, name); used.add(name); }
  }
  const pool = (fam) => lkFixtures.filter((f) => f.family === fam && !used.has(f.name)).sort((a, b) => natural(a.name, b.name));
  // first pass: same family; second pass: the fallbacks
  for (const pass of [0, 1]) {
    for (const sf of stageFixtures) {
      if (assign.has(sf.id)) continue;
      const fams = CAN_DRIVE[sf.family] || [];
      const tryFams = pass === 0 ? fams.slice(0, 1) : fams.slice(1);
      for (const fam of tryFams) {
        const next = pool(fam)[0];
        if (next) { assign.set(sf.id, next.name); used.add(next.name); break; }
      }
    }
  }
  return {
    assign,
    unusedLk: lkFixtures.filter((f) => !used.has(f.name) && !reserved.has(f.name)).map((f) => f.name).sort(natural),
    unmatched: stageFixtures.filter((f) => !assign.has(f.id)).map((f) => f.id),
  };
}
