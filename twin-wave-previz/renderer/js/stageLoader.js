// Reads previz_stages.json (written by src/export_stages.py) into one tidy shape, and gives every
// fixture a stable id so one patch can serve all 44 stages (the same physical rig moves between designs).
//
// Fixture ids name the role, not the stage: "Beam A1", "Flood wash 2", "Uplight L1a", "Tube 8′ 3".

export function familyOf(kind) {
  switch (kind) {
    case '300Beam':
    case 'MovingBeam': return 'beam';
    case '440Flood': return 'flood';
    case '32Par': return 'par';
    case '3BAT': return 'uplight';
    case '9BAT': return 'bigUplight';
    case '8Tube': return 'tube8';
    case '4Tube': return 'tube4';
    case 'AirTube': return 'airTube';
    case 'Lazer': return 'laser';
    default: return 'other';
  }
}

const LABEL = {
  beam: 'Beam', flood: 'Flood', par: 'Par', uplight: 'Uplight', bigUplight: 'Big uplight',
  tube8: 'Tube 8′', tube4: 'Tube 4′', airTube: 'Air tube', laser: 'Laser', other: 'Fixture',
};

export function normaliseStages(json) {
  const report = [];
  if (!json || !Array.isArray(json.stages)) throw new Error('This file has no "stages" list. Is it previz_stages.json?');
  if (json.units && json.units !== 'metres') report.push(`Units say "${json.units}", expected metres.`);
  const stages = json.stages.map((s) => normaliseStage(s, report));
  return { bpm: json.bpm || 128, stages, report };
}

function normaliseStage(s, report) {
  const st = {
    key: s.key,
    title: s.title || s.key,
    group: s.group || 'Stages',
    idea: s.idea || '',
    posts: s.posts || [],
    bars: s.bars || [],
    scrim: s.scrim && Array.isArray(s.scrim.points) ? s.scrim : null,
    sails: s.sails || [],
    stands: s.stands || [],
    fabrics: s.fabrics || [],
    ropes: s.ropes || [],
    membranes: (s.membranes || []).filter((m) => Array.isArray(m.points) && m.points.length > 1),
    crowd: s.crowd && s.crowd.w > 0 && s.crowd.d > 0 ? {
      w: s.crowd.w, d: s.crowd.d,
      // in the round: the crowd area is centred on the riser and keeps clear of `keep` (half sizes, metres)
      round: !!s.crowd.round, keep: s.crowd.round ? (s.crowd.keep || [3.4, 2.6]) : null,
    } : null,
    parts: s.parts || null,     // { own: [...], buy: [...], checks: [...] } for designed stages
    projectors: (s.projectors || []).map((p, i) => ({ index: i, pos: p })),
    riser: s.riser || { cx: 0, cy: -1.8288, w: 2.4384, d: 2.4384, h: 1.2192 },
    djY: typeof s.dj_y === 'number' ? s.dj_y : -1.8288,
    stacks: s.stacks || [],
    cue: s.cue || null,
    fixtures: [],
    warnings: [],
  };

  // Fixtures, with ids by role.
  const counters = {};
  const next = (key) => (counters[key] = (counters[key] || 0) + 1);
  for (const f of s.fixtures || []) {
    const family = familyOf(f.kind);
    let id;
    if (family === 'beam') id = `Beam ${f.group}${next('beam' + f.group)}`;
    else if (family === 'uplight' && f.sail) id = `Uplight ${f.sail}`;
    else if (family === 'uplight' && f.group && f.group !== 'up') id = `Uplight ${f.group}`;
    else id = `${LABEL[family]} ${f.group && !['up', 'floorline', 'fx'].includes(f.group) ? f.group + ' ' : ''}${next(family + f.group)}`;
    // keep ids unique inside a stage
    if (st.fixtures.some((x) => x.id === id)) id = `${id} #${next('dup' + id)}`;
    st.fixtures.push({
      id,
      kind: f.kind,
      family,
      group: f.group || '',
      pos: f.pos || (f.a && f.b ? mid(f.a, f.b) : null),
      a: f.a || null,
      b: f.b || null,
      aim: f.aim || null,
      sail: f.sail || null,
    });
  }
  // Tubes in the air (stands rigs) are drawn and lit like fixtures too, so they can be patched.
  (s.tubes || []).forEach((t, i) => {
    st.fixtures.push({ id: `Air tube ${i + 1}`, kind: 'AirTube', family: 'airTube', group: 'air', pos: mid(t.a, t.b), a: t.a, b: t.b, aim: null, sail: null });
  });

  for (const f of st.fixtures) if (!f.pos) st.warnings.push(`${f.id}: no position, skipped.`);
  st.fixtures = st.fixtures.filter((f) => f.pos);

  // Projector roles: for the Dec 2 stages the first is the G6900, the next two the short throws.
  st.projectors.forEach((p, i) => (p.name = i === 0 ? 'P1 · Epson G6900 (long throw)' : `P${i + 1} · short throw ${i}`));

  if (st.warnings.length) report.push(`${st.title}: ${st.warnings.length} note(s).`);
  return st;
}

function mid(a, b) {
  return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2];
}

// Default projector targets. The offline renderer projected onto the scrim, each projector
// covering a horizontal span of it (cue.proj.spans). Without spans: P1 the whole scrim, P2 the
// left half, P3 the right half. Stages without a scrim aim the projectors at the sails.
export function defaultProjectorTargets(stage) {
  const n = stage.projectors.length;
  const spans = stage.cue?.proj?.spans;
  return stage.projectors.map((p, i) => {
    let span = spans && spans[i] ? spans[i] : i === 0 ? [0, 1] : i === 1 ? [0, 0.52] : [0.48, 1];
    if (n === 1) span = [0, 1];
    const t = stage.cue?.proj?.targets?.[i];
    if (t) return { scrim: !!t.scrim && !!stage.scrim, sails: t.sails || 'none', membranes: t.membranes === 'left' || t.membranes === 'right' ? t.membranes : !!t.membranes, span: [...(t.span || span)] };
    if (stage.scrim) return { scrim: true, sails: 'all', span: [...span] };
    return { scrim: false, sails: i === 0 ? 'all' : i === 1 ? 'left' : 'right', span: [0, 1] };
  });
}
