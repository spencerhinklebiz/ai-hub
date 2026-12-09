// Keeps the imported Lightkey patch and links the previz's fixtures to it.
//
// The patch is shared by every stage (a fixture called "Beam A1" keeps its address on every
// stage). A linked entry carries the Lightkey fixture's name (entry.lk) and follows it when the
// show is imported again. A stage fixture with no Lightkey fixture is set dark (entry.off), so it
// never shows draft addresses that Lightkey isn't sending.
//
// Lightkey fixtures that aren't on a stage can be placed on it: placed fixtures are stored per
// stage (settings.placed[stageKey]) and are named after the Lightkey fixture.

import { readLightkeyProject, readLightkeyTable, profileFromLightkey, guessFamily, matchToStage, profileIdFor, KIND_FOR_FAMILY } from './lightkey.js';

export class LightkeyLink {
  constructor(app) { this.app = app; }

  get data() { return this.app.settings.lightkey || null; }
  get fixtures() { return this.data?.fixtures || []; }
  fixture(name) { return this.fixtures.find((f) => f.name === name) || null; }

  // ---- import
  importFile(fileName, bytes) {
    const app = this.app;
    const lib = app.library;
    const isProject = /\.lightkeyproj$/i.test(fileName) || String.fromCharCode(...bytes.subarray(0, 6)) === 'bplist';
    const prev = new Map(this.fixtures.map((f) => [f.name, f]));
    const fallbackFor = (fam) => lib.get(lib.defaultFor(KIND_FOR_FAMILY[fam] || 'Other'));
    const draftTypes = [];
    let fixtures;

    if (isProject) {
      const { fixtures: fx, lxProfiles } = readLightkeyProject(bytes);
      const made = new Map();
      for (const f of fx) {
        const lx = lxProfiles.get(f.lxProfileUUID);
        if (!lx) throw new Error(`${f.name}: its fixture profile is missing from the file.`);
        const first = profileFromLightkey(lx, f.personalityIndex);
        f.family = prev.get(f.name)?.familySet ? prev.get(f.name).family : guessFamily(f, first);
        f.familySet = !!prev.get(f.name)?.familySet;
        const key = `${f.lxProfileUUID}:${f.personalityIndex}`;
        if (!made.has(key)) {
          const prof = lib.upsert(profileFromLightkey(lx, f.personalityIndex, { source: `Lightkey show ${fileName}`, family: f.family, fallback: fallbackFor(f.family) }));
          made.set(key, prof.id);
        }
        f.profile = made.get(key);
        delete f.lxProfileUUID;
        delete f.personalityIndex;
      }
      fixtures = fx;
    } else {
      fixtures = readLightkeyTable(new TextDecoder().decode(bytes)).fixtures;
      for (const f of fixtures) {
        const id = profileIdFor(f.manufacturer, f.model, f.mode);
        const known = lib.get(id);
        f.family = prev.get(f.name)?.familySet ? prev.get(f.name).family : guessFamily(f, known);
        f.familySet = !!prev.get(f.name)?.familySet;
        if (!known || (!known.verified && known.channels.length !== f.channels)) {
          // the export has no channel layout: start from the draft type, sized to Lightkey's channel count
          const fb = fallbackFor(f.family);
          const n = f.channels || fb.channels.length;
          const channels = Array.from({ length: n }, (_, i) => fb.channels[i] || { type: 'ignore', label: 'unknown' });
          lib.upsert({ ...fb, id, name: `${f.manufacturer} ${f.model} · ${f.mode} (${n} ch) · draft`, verified: false,
            source: `Lightkey export ${fileName}: no channel layout in this file, channels copied from the draft "${fb.name}". Import the .lightkeyproj show for the real layout.`, channels });
          if (!draftTypes.includes(id)) draftTypes.push(id);
        }
        f.profile = id;
      }
    }

    const names = new Set();
    for (const f of fixtures) {
      if (names.has(f.name)) throw new Error(`Two Lightkey fixtures are both called "${f.name}". Give them different short names in Lightkey.`);
      names.add(f.name);
    }
    app.settings.lightkey = { file: fileName, importedAt: new Date().toISOString(), fromProject: isProject, draftTypes, fixtures };
    return { count: fixtures.length, types: new Set(fixtures.map((f) => f.profile)).size, draftTypes: draftTypes.length, fromProject: isProject };
  }

  setFamily(name, family) {
    const f = this.fixture(name);
    if (f) { f.family = family; f.familySet = true; }
  }

  // ---- links (stored per stage: see Patch)
  link(stageKey, id, name) {
    const f = this.fixture(name);
    if (!f) return;
    this.app.patch.setFor(stageKey, id, { profile: f.profile, universe: f.universe, address: f.address, lk: name, off: false, auto: false });
  }

  setDark(stageKey, id) { this.app.patch.setFor(stageKey, id, { lk: null, off: true, auto: false }); }

  // after a new import: every linked fixture follows its Lightkey fixture, or goes dark if it is gone
  refreshLinks() {
    let followed = 0, gone = 0;
    for (const [stageKey, id, e] of [...this.app.patch.all()]) {
      if (!e.lk) continue;
      if (this.fixture(e.lk)) { this.link(stageKey, id, e.lk); followed++; } else { this.setDark(stageKey, id); gone++; }
    }
    return { followed, gone };
  }

  // Pair one stage's fixtures with Lightkey fixtures. keep: leave this stage's existing links
  // alone and only pair the rest; otherwise start the stage from scratch.
  applyToStage(stage, { keep = true } = {}) {
    const fx = this.stageFixtures(stage);
    const pinned = new Map();
    if (keep) for (const f of fx) { const e = this.app.patch.getFor(stage.key, f.id); if (e?.lk && !e.auto && this.fixture(e.lk)) pinned.set(f.id, e.lk); }
    const m = matchToStage(this.fixtures, fx, pinned, this.reserved(stage));
    for (const f of fx) {
      const name = m.assign.get(f.id);
      if (name) this.link(stage.key, f.id, name);
      else this.setDark(stage.key, f.id);
    }
    return m;
  }

  applyToAll(stages, { keep = false } = {}) {
    let linked = 0, dark = 0;
    for (const s of stages) {
      const m = this.applyToStage(s, { keep });
      linked += m.assign.size;
      dark += m.unmatched.length;
    }
    return { linked, dark };
  }

  // A stage with no pairings of its own yet (e.g. a stages file loaded after the import).
  fillNew(stage) {
    const own = this.app.patch.staged[stage.key] || {};
    const fresh = this.stageFixtures(stage).filter((f) => !own[f.id]);
    if (!fresh.length || !this.fixtures.length) return 0;
    this.applyToStage(stage, { keep: true });
    return fresh.length;
  }

  // Lightkey fixtures that drive nothing on this stage
  unused(stage) {
    const used = new Set(stage.fixtures.map((f) => this.app.patch.getFor(stage.key, f.id)).filter((e) => e && !e.off).map((e) => e.lk).filter(Boolean));
    return this.fixtures.filter((f) => !used.has(f.name));
  }

  // ---- placed fixtures
  placed(stageKey) { return (this.app.settings.placed ||= {})[stageKey] ||= []; }

  // the stage design's own fixtures (placed ones are linked by name and left alone)
  stageFixtures(stage) { return stage.baseFixtures || stage.fixtures; }
  reserved(stage) { return new Set(this.placed(stage.key).map((p) => p.lk)); }

  addPlaced(stageKey, def) {
    const list = this.placed(stageKey).filter((p) => p.id !== def.id);
    list.push(def);
    this.app.settings.placed[stageKey] = list;
    this.link(stageKey, def.id, def.lk);
  }

  removePlaced(stageKey, id) {
    this.app.settings.placed[stageKey] = this.placed(stageKey).filter((p) => p.id !== id);
  }
}
