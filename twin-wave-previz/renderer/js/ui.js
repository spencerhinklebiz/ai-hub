// Side panels and top bar.

import { el } from './util.js';
import { CHANNEL_TYPES, CATEGORIES, sanitiseProfile } from './patch.js';
import { VIEW_CHOICES, pickVideoType } from './recorder.js';
import { FAMILY_LABEL } from './lightkey.js';
import { BACKGROUNDS } from './backgrounds.js';
import { LOOKS } from './looks.js';
import { BOOTHS } from './booths.js';
import { buildReport } from './report.js';

function fill(node, ...kids) {
  node.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
}

export function buildPanels(app) {
  const $ = (id) => document.getElementById(id);

  // ---- tabs
  for (const b of document.querySelectorAll('#tabs button')) {
    b.onclick = () => {
      document.querySelectorAll('#tabs button').forEach((x) => x.classList.toggle('on', x === b));
      document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('on', t.id === `tab-${b.dataset.tab}`));
      if (b.dataset.tab !== 'record') app.recorder.closeAudio(); // release the audio input when not needed
      renderTab(b.dataset.tab);
    };
  }
  window.addEventListener('keydown', (e) => {
    if (e.code === 'Tab' && !e.target.closest('input, select, textarea')) {
      e.preventDefault();
      document.body.classList.toggle('nopanel');
      app.resize();
    }
  });

  // ---- top bar
  const pick = $('stagePick');
  const fillStages = () => {
    pick.innerHTML = '';
    const groups = new Map();
    for (const s of app.stages) {
      if (!groups.has(s.group)) groups.set(s.group, el('optgroup', { label: s.group }));
      groups.get(s.group).append(el('option', { value: s.key }, s.title));
    }
    for (const g of groups.values()) pick.append(g);
    pick.value = app.stage.key;
  };
  pick.onchange = () => app.setStage(pick.value);
  // Record: stops a running recording, otherwise opens the Record tab to set one up
  const openTab = (name) => document.querySelector(`#tabs button[data-tab="${name}"]`).click();
  $('btnRecord').onclick = () => {
    if (app.recorder.active) app.stopRecording();
    else { document.body.classList.remove('nopanel'); app.resize(); openTab('record'); }
  };
  $('pillUpdate').onclick = () => app.bridge.updates.check({ interactive: true });
  $('camMode').onchange = (e) => app.cam.setMode(e.target.value);
  for (const b of document.querySelectorAll('#camBar [data-preset]')) b.onclick = () => app.cam.preset(b.dataset.preset);

  const renderers = { stage: renderStage, patch: renderPatch, fixtures: renderFixtures, dmx: renderDmx, video: renderVideo, view: renderView, record: renderRecord, phone: renderPhone };
  const current = () => document.querySelector('#tabs button.on')?.dataset.tab;
  function renderTab(name) { renderers[name]?.(); }

  app.on((evt) => {
    if (evt === 'stage') { fillStages(); renderTab(current()); }
    if (evt === 'camera') $('camMode').value = app.cam.mode;
    if (evt === 'projectors' && current() === 'video') renderTab('video');
    if (evt === 'background' && current() === 'view') renderTab('view');
    if (evt === 'tick') {
      $('label').innerHTML = app.cam.label().join('<br>');
      const live = app.dmxLive();
      const pd = $('pillDmx');
      const st = app.dmxStatus;
      const listening = st && (st.artnet || st.sacn);
      pd.textContent = app.looks.active ? `Look: ${app.looks.look.label}` : live ? 'DMX: receiving' : listening ? 'DMX: listening, nothing yet' : 'DMX: not listening';
      pd.className = `pill ${app.looks.active || live ? 'ok' : listening ? 'warn' : 'bad'}`;
      const src = app.projection.source;
      const pv = $('pillVideo');
      const hasTex = !!src.texture();
      pv.textContent = `Video: ${src.label}${src.size ? ` ${src.size[0]}×${src.size[1]}` : ''}`;
      pv.className = `pill ${src.kind === 'grid' ? 'warn' : hasTex ? 'ok' : src.kind === 'none' ? '' : 'bad'}`;
      $('pillPower').textContent = `Power ≈ ${Math.round(app.rig.totalWatts)} W · ${(app.rig.totalWatts / 120).toFixed(1)} A @120 V`;
      $('pillFps').textContent = `${app.fps.toFixed(0)} fps`;
      $('pillFps').className = `pill ${app.fps >= 50 ? 'ok' : app.fps >= 30 ? 'warn' : 'bad'}`;
      if (current() === 'dmx') updateDmxLive();
    }
    if (evt === 'dmx-status' && current() === 'dmx') renderDmxStatus();
    if (evt === 'record') {
      $('btnRecord').classList.toggle('on', app.recorder.active);
      $('btnRecord').textContent = app.recorder.active ? '■ Stop' : '● Record';
      if (current() === 'record') renderRecord();
    }
    if (evt === 'recorded' && current() === 'record') renderRecord();
    if (evt === 'fixtures') renderTab(current());
    if (evt === 'phone' && current() === 'phone') renderPhone();
    if (evt === 'update') {
      const u = app.updateInfo;
      const show = !!(u && u.available);
      $('pillUpdate').hidden = !show;
      if (show) $('pillUpdate').textContent = u.mode === 'source' ? 'Update available' : `Update: ${u.version}`;
      if (current() === 'view') renderView();
    }
  });

  // ================= Stage =================
  function renderStage() {
    const t = $('tab-stage');
    const s = app.stage;
    const fam = {};
    for (const f of s.fixtures) fam[f.family] = (fam[f.family] || 0) + 1;
    const famTxt = Object.entries(fam).map(([k, n]) => `${n} ${k}`).join(', ');
    fill(t, 
      el('h3', {}, s.title),
      el('p', { class: 'small' }, s.group),
      el('p', {}, s.idea || 'No design note for this stage.'),
      el('h3', {}, 'In this stage'),
      el('p', {}, `${s.sails.length} sails · ${s.scrim ? (s.scrim.vertical ? 'scrim as a backdrop' : 'scrim overhead') : 'no scrim'} · ${s.posts.length} posts · ${s.stands.length} stands · ${s.projectors.length} projectors`),
      el('p', {}, `${s.fixtures.length} fixtures: ${famTxt}`),
      s.crowd ? el('p', {}, `Crowd area ${Math.round(s.crowd.w / 0.3048)}′ × ${Math.round(s.crowd.d / 0.3048)}′`) : null,
      s.membranes.length ? el('p', {}, `${s.membranes.length} canopy fabric piece${s.membranes.length > 1 ? 's' : ''}`) : null,
      ...(s.parts ? [
        el('h3', {}, 'Parts'),
        s.parts.own?.length ? el('p', { class: 'small' }, 'From the kit: ' + s.parts.own.join(' · ')) : null,
        s.parts.buy?.length ? el('p', {}, 'To buy or rent: ' + s.parts.buy.join(' · ')) : null,
        s.parts.checks?.length ? el('p', { class: 'note' }, 'Check before building: ' + s.parts.checks.join(' ')) : null,
      ] : []),
      s.group.includes('Sept') || s.group.includes('Oct') ? el('p', { class: 'note' }, 'Earlier rig: its depth (upstage/downstage) was assumed, because the source drawings were flat elevations.') : null,
      s.warnings.length ? el('p', { class: 'note' }, s.warnings.join(' ')) : null,
      el('h3', {}, 'Files'),
      el('p', { class: 'small' }, `Stages from: ${app.stagesPath}`),
      el('div', { class: 'row' },
        el('button', { onclick: () => app.menu('open-stages') }, 'Open stages file…'),
        el('button', { onclick: () => app.menu('open-show') }, 'Open show…'),
        el('button', { onclick: () => app.menu('save-show') }, 'Save show…')),
      el('div', { class: 'row' },
        el('button', { onclick: () => app.menu('screenshot') }, 'Save screenshot…'),
        el('button', { onclick: () => app.menu('export-masks') }, 'Export projector masks…')),
      el('div', { class: 'row' },
        el('button', { title: 'Plan, front and side drawings, parts, checks and projector throws, as a PDF for a rigger or a client', onclick: async (e) => {
          const b = e.currentTarget; b.disabled = true;
          try {
            const pdf = await app.bridge.htmlToPdf(buildReport(app));
            if (!pdf) { app.toast('The design report needs the desktop app.', true); return; }
            const r = await app.bridge.saveBinary('Save the design report', `${app.stage.key}-report.pdf`, pdf);
            if (r) app.toast(`Saved ${r}`);
          } catch (err) { app.toast(`Design report: ${err.message}`, true); } finally { b.disabled = false; }
        } }, 'Design report (PDF)…')),
      el('p', { class: 'small' }, 'A show file keeps the patch, your fixture types, the video layout, projector settings and the view.'),
    );
  }

  // ================= Patch =================
  function renderPatch() {
    const t = $('tab-patch');
    const ids = app.stage.fixtures.map((f) => f.id);
    const conflicts = app.patch.conflicts(ids, app.library);
    const profiles = app.library.all();
    const lk = app.lk;
    const lkFx = lk.fixtures;
    const placedIds = new Set(lk.placed(app.stage.key).map((p) => p.id));
    const changed = () => { app.refreshFixtures(); };
    const usedBy = new Map();
    for (const f of app.stage.fixtures) { const e = app.patch.get(f.id); if (e?.lk && !e.off) usedBy.set(e.lk, f.id); }

    const lkSelect = (f, e) => {
      const opts = [el('option', { value: '', selected: !e.lk }, e.off ? 'dark: not in Lightkey' : '—')];
      const same = lkFx.filter((x) => x.family === f.family || (f.family === 'airTube' && /^tube/.test(x.family)));
      const other = lkFx.filter((x) => !same.includes(x));
      const opt = (x) => el('option', { value: x.name, selected: e.lk === x.name }, `${x.name} · ${x.universe}/${x.address}${usedBy.has(x.name) && usedBy.get(x.name) !== f.id ? ` (now on ${usedBy.get(x.name)})` : ''}`);
      if (same.length) opts.push(el('optgroup', { label: `Same kind (${FAMILY_LABEL[f.family] || f.family})` }, ...same.map(opt)));
      if (other.length) opts.push(el('optgroup', { label: 'Other Lightkey fixtures' }, ...other.map(opt)));
      return el('select', { disabled: placedIds.has(f.id), onchange: (ev) => {
        const name = ev.target.value;
        const k = app.stage.key;
        if (!name) lk.setDark(k, f.id);
        else {
          // a Lightkey fixture drives one fixture per stage: the one it was on goes dark
          const prev = usedBy.get(name);
          if (prev && prev !== f.id) { lk.setDark(k, prev); app.toast(`${prev} is now dark (${name} moved to ${f.id}).`); }
          lk.link(k, f.id, name);
        }
        changed();
      } }, ...opts);
    };

    const rows = app.stage.fixtures.map((f) => {
      const e = app.patch.get(f.id) || {};
      const prof = app.library.get(e.profile);
      const n = prof?.channels.length || 0;
      // a change by hand unlinks the fixture from Lightkey
      const update = (k, v) => { app.patch.set(f.id, { [k]: v, lk: null, off: false, auto: false }); changed(); };
      const sel = el('select', { onchange: (ev) => update('profile', ev.target.value) },
        ...profiles.map((p) => el('option', { value: p.id, selected: p.id === e.profile }, `${p.name}${p.verified ? '' : ' (unverified)'}`)));
      const mover = prof && prof.channels.some((c) => c.type === 'pan');
      const tr = el('tr', { class: `${conflicts.has(f.id) ? 'conflict' : ''} ${app.rig.selected === f.id ? 'sel' : ''} ${e.off ? 'dark' : ''}` },
        el('td', { style: 'cursor:pointer', title: 'Show this fixture in the view', onclick: () => {
          if (app.editor.on) { app.editor.start(f.id); renderPatch(); return; }
          app.rig.select(app.rig.selected === f.id ? null : f.id); renderPatch();
        } },
          f.id, placedIds.has(f.id) ? el('span', { class: 'badge' }, 'placed') : null, f.edited ? el('span', { class: 'badge', title: 'Moved or re-aimed in the fixture editor' }, 'edited') : null),
        lkFx.length ? el('td', {}, lkSelect(f, e)) : null,
        el('td', {}, sel),
        el('td', {}, el('input', { type: 'number', min: 1, max: 63999, value: e.universe ?? 1, disabled: !!e.off, onchange: (ev) => update('universe', +ev.target.value) })),
        el('td', {}, el('input', { type: 'number', min: 1, max: 512, value: e.address ?? 1, disabled: !!e.off, onchange: (ev) => update('address', +ev.target.value) })),
        el('td', { class: 'small' }, e.off ? 'dark' : n ? `to ${(e.address ?? 1) + n - 1}` : ''),
        el('td', {}, mover && !e.off ? el('span', {},
          el('label', { title: 'Invert pan' }, el('input', { type: 'checkbox', checked: !!e.panInvert, onchange: (ev) => { app.patch.set(f.id, { panInvert: ev.target.checked }); changed(); } }), 'P'),
          el('label', { title: 'Invert tilt' }, el('input', { type: 'checkbox', checked: !!e.tiltInvert, onchange: (ev) => { app.patch.set(f.id, { tiltInvert: ev.target.checked }); changed(); } }), 'T')) : ''),
        el('td', {}, el('span', {},
          el('button', { title: 'Move or aim it in the view', onclick: () => app.editor.start(f.id) }, 'Edit'),
          placedIds.has(f.id) ? el('button', { title: 'Take it off this stage', onclick: () => app.removePlaced(f.id) }, '×') : null)),
      );
      return tr;
    });

    fill(t,
      el('h3', {}, 'Lightkey'),
      lightkeyBox(),
      el('h3', {}, 'Patch'),
      el('p', {}, lkFx.length
        ? `Each fixture follows the Lightkey fixture picked for it. Pairings are saved per stage (${app.stage.title} here). Fixtures set to dark get no DMX. Changing a type or address by hand unlinks that fixture from Lightkey. Click a name to find it in the view.`
        : 'Set each fixture\'s type and DMX address to match Lightkey, or import your Lightkey show above. One patch serves every stage: a fixture with the same name (Beam A1, Flood wash 2…) keeps its address when you switch stages. Click a name to find it in the view.'),
      conflicts.size ? el('p', { class: 'note' }, `${conflicts.size} fixtures overlap or run past channel 512 (in red).`) : null,
      el('div', { class: 'row' },
        lkFx.length ? null : el('button', { onclick: () => { const n = app.patch.autoPatch(app.stage.fixtures, app.library).length; changed(); app.toast(n ? `Patched ${n}.` : 'Everything here is already patched.'); } }, 'Patch the unpatched'),
        lkFx.length ? null : el('button', { onclick: () => { if (!confirm('Clear the addresses of every fixture in this stage and patch them again from universe 1, channel 1?')) return; ids.forEach((id) => app.patch.remove(id)); app.patch.autoPatch(app.stage.fixtures, app.library); changed(); } }, 'Re-patch this stage'),
        el('button', { onclick: exportPatchCsv }, 'Export CSV…')),
      el('h3', {}, 'Fixture positions'),
      el('p', {}, 'Move and aim fixtures by hand: click one in the view, then Move (click where it goes) or Aim (click what it points at). Arrows nudge the aim, ⌥ arrows and , . nudge the position. Edits are saved per stage and in show files; the stage design itself is not changed.'),
      el('div', { class: 'row' },
        app.editor.on ? el('button', { onclick: () => app.editor.stop() }, 'Done editing') : el('button', { onclick: () => app.editor.start() }, 'Edit fixtures in the view'),
        app.editor.count(app.stage.key) ? el('button', { onclick: () => { if (confirm(`Put all ${app.editor.count(app.stage.key)} edited fixtures on ${app.stage.title} back as designed?`)) app.editor.resetStage(); } }, `Reset ${app.editor.count(app.stage.key)} edited`) : null),
      el('table', {}, el('thead', {}, el('tr', {}, el('th', {}, 'Fixture'), lkFx.length ? el('th', {}, 'Lightkey') : null, el('th', {}, 'Type'), el('th', {}, 'Univ'), el('th', {}, 'Addr'), el('th', {}, ''), el('th', {}, 'Invert'), el('th', {}, ''))), el('tbody', {}, ...rows)),
    );
  }

  function renderPhone() {
    const t = $('tab-phone');
    const ph = app.phone;
    if (!ph.available) { fill(t, el('h3', {}, 'Phone'), el('p', {}, 'The phone link needs the desktop app.')); return; }
    const s = ph.status || {};
    const intro = el('p', {}, 'Look at this stage on your phone: scan the code with the phone\'s camera (same Wi-Fi as this computer). ',
      el('b', {}, 'Walk it in AR'), ' opens the stage full size in the camera with Apple\'s AR Quick Look, frozen as it looks here when you open it. ',
      el('b', {}, 'Live look'), ' streams this previz live; drag or turn the phone to look around, and jump between spots in the crowd.');
    if (!s.on) {
      fill(t, el('h3', {}, 'Phone'), intro,
        s.error ? el('p', { class: 'note' }, s.error) : null,
        el('div', { class: 'row' }, el('button', { onclick: () => ph.start() }, 'Turn on the phone link')),
        el('p', { class: 'small' }, 'This starts a small web server on your local network only. The first time, macOS may ask whether to accept incoming connections: choose Allow.'));
      return;
    }
    const last = s.lastExport;
    fill(t, el('h3', {}, 'Phone'), intro,
      ph.qr ? el('img', { src: ph.qr, alt: 'QR code', style: 'width:220px;height:220px;display:block;margin:8px 0;border-radius:8px;background:#fff' }) : null,
      el('p', {}, 'Or type: ', el('b', {}, s.url || '(no network address: is Wi-Fi on?)')),
      el('p', {}, s.live ? `A phone is watching live (${ph.fps} pictures a second).` : 'No phone is watching live.'),
      el('p', {}, ph.exporting ? 'Making the AR file…' : last ? `Last AR file: ${(last.bytes / 1e6).toFixed(1)} MB at ${new Date(last.at).toLocaleTimeString()}.` : 'No AR file sent yet.'),
      el('div', { class: 'row' },
        (() => {
          const sel = el('select', {}, el('option', { value: '' }, 'As it looks now'), ...LOOKS.map((l) => el('option', { value: l.id }, l.label)));
          return el('span', {}, sel, ' ', el('button', { onclick: async () => { try { const r = await ph.saveFile(sel.value || null); if (r) app.toast(`Saved ${r}`); } catch (e) { app.toast(`AR file: ${e.message}`, true); } } }, 'Save AR file…'));
        })(),
        el('button', { onclick: () => ph.stop() }, 'Turn off')),
      el('p', { class: 'small' }, 'The AR file is the look at the moment the phone opens it: lights, colours and the projected picture, but no moving beams or video. Turn on House lights (View tab) first to see unlit structure. Turning the phone to look needs the secure page: Safari warns once about its certificate, which this computer made itself.'),
      s.secureUrl ? null : el('p', { class: 'small' }, 'The secure page isn\'t running, so phones can only drag to look.'));
  }

  function lightkeyBox() {
    const lk = app.lk;
    const d = lk.data;
    const importBtn = el('button', { class: 'primary', onclick: () => app.importLightkey() }, d ? 'Import again…' : 'Import from Lightkey…');
    if (!d) {
      return el('div', { class: 'lkbox' },
        el('p', {}, 'Bring in your Lightkey patch: addresses, modes and fixture types. Use the show file (.lightkeyproj): it includes each fixture\'s channel layout. The fixture export (.tsv) has addresses only. Lightkey\'s 2D stage layout is not used.'),
        importBtn);
    }
    const unused = lk.unused(app.stage);
    const when = new Date(d.importedAt).toLocaleString();
    const famSel = (f) => el('select', { title: 'What kind of fixture this is (used for pairing and for placing)', onchange: (e) => { lk.setFamily(f.name, e.target.value); app.save(); renderPatch(); } },
      ...Object.entries(FAMILY_LABEL).filter(([k]) => k !== 'airTube').map(([k, l]) => el('option', { value: k, selected: f.family === k }, l)));
    return el('div', { class: 'lkbox' },
      el('p', {}, `${d.file} · ${d.fixtures.length} fixtures · imported ${when}${d.fromProject ? '' : ' · from the export: channel layouts are drafts'}`),
      el('div', { class: 'row' }, importBtn,
        el('button', { title: 'Pair this stage\'s fixtures with Lightkey again, from scratch', onclick: () => { lk.applyToStage(app.stage, { keep: false }); app.refreshFixtures(); app.toast('Paired this stage again.'); } }, 'Pair this stage again'),
        el('button', { title: 'Pair every stage that is not paired yet; pairings you set are kept', onclick: () => { const r = lk.applyToAll(app.stages, { keep: true }); app.refreshFixtures(); app.toast(`Paired ${r.linked} fixtures across ${app.stages.length} stages.`); } }, 'Pair every stage')),
      unused.length ? el('div', {},
        el('p', { class: 'small' }, `Not on this stage (${unused.length}): pair them with a fixture below, or place them.`),
        el('table', {}, el('tbody', {}, ...unused.map((f) => el('tr', {},
          el('td', {}, f.name),
          el('td', { class: 'small' }, `${f.universe}/${f.address} · ${f.manufacturer} ${f.model}`),
          el('td', {}, famSel(f)),
          el('td', {}, el('button', { onclick: () => app.startPlacing(f.name) }, 'Place…'))))))) :
        el('p', { class: 'small' }, 'Every Lightkey fixture is on this stage.'),
      el('details', {}, el('summary', { class: 'small' }, `All Lightkey fixtures (${d.fixtures.length})`),
        el('table', {}, el('tbody', {}, ...d.fixtures.map((f) => el('tr', {},
          el('td', {}, f.name), el('td', { class: 'small' }, `${f.universe}/${f.address} · ${f.channels} ch · ${f.manufacturer} ${f.model} ${f.mode}`), el('td', {}, famSel(f))))))),
    );
  }

  function exportPatchCsv() {
    const lines = ['Fixture,Lightkey,Type,Universe,Address,Channels'];
    for (const f of app.stage.fixtures) {
      const e = app.patch.get(f.id);
      if (!e) continue;
      const p = app.library.get(e.profile);
      if (e.off) { lines.push(`"${f.id}","","dark",,,`); continue; }
      lines.push(`"${f.id}","${e.lk || ''}","${p?.name || e.profile}",${e.universe},${e.address},${p?.channels.length || ''}`);
    }
    app.bridge.saveText('Export patch', `patch_${app.stage.key}.csv`, lines.join('\n'));
  }

  // ================= Fixture types =================
  let editing = null;
  function renderFixtures() {
    const t = $('tab-fixtures');
    const all = app.library.all();
    if (!editing || !app.library.get(editing)) editing = all[0].id;
    const p = app.library.get(editing);
    const ro = !!p.builtin;
    const list = el('select', { size: 8, style: 'width:100%', onchange: (e) => { editing = e.target.value; renderFixtures(); } },
      ...all.map((x) => el('option', { value: x.id, selected: x.id === editing }, `${x.name}${x.verified ? '' : '  (unverified)'}${x.builtin ? '' : '  ✎'}`)));
    const draft = structuredClone(p);
    const field = (label, key, type = 'text', opts = {}) => el('div', { class: 'row' }, el('label', {}, label),
      el('input', { class: 'grow', type, value: draft[key] ?? '', disabled: ro, oninput: (e) => (draft[key] = type === 'number' ? +e.target.value : e.target.value), ...opts }));
    const chanRows = el('div', {});
    const drawChannels = () => {
      fill(chanRows, ...draft.channels.map((c, i) => el('div', { class: 'chan' },
        el('span', { class: 'small' }, i + 1),
        el('select', { disabled: ro, onchange: (e) => (c.type = e.target.value) }, ...CHANNEL_TYPES.map((ty) => el('option', { value: ty, selected: ty === c.type }, ty))),
        el('input', { placeholder: 'label', value: c.label || '', disabled: ro, oninput: (e) => (c.label = e.target.value) }),
        el('button', { disabled: ro || i === 0, title: 'Up', onclick: () => { [draft.channels[i - 1], draft.channels[i]] = [draft.channels[i], draft.channels[i - 1]]; drawChannels(); } }, '↑'),
        el('button', { disabled: ro || i === draft.channels.length - 1, title: 'Down', onclick: () => { [draft.channels[i + 1], draft.channels[i]] = [draft.channels[i], draft.channels[i + 1]]; drawChannels(); } }, '↓'),
        el('button', { disabled: ro, title: 'Remove', onclick: () => { draft.channels.splice(i, 1); drawChannels(); } }, '×'))));
    };
    drawChannels();
    const wheelTxt = (draft.colorWheel || []).map((s) => `${s.from}-${s.to} ${s.color} ${s.name || ''}`.trim()).join('\n');
    const shutTxt = (draft.shutter || []).map((s) => `${s.from}-${s.to} ${s.mode}${s.mode === 'strobe' ? ` ${s.hzFrom}-${s.hzTo}` : ''}`).join('\n');
    const wheelArea = el('textarea', { disabled: ro }, wheelTxt);
    const shutArea = el('textarea', { disabled: ro }, shutTxt);
    const spinIn = el('input', { disabled: ro, placeholder: 'e.g. 128-255', value: draft.colorWheelSpin ? `${draft.colorWheelSpin.from}-${draft.colorWheelSpin.to}` : '' });
    const cat = el('select', { disabled: ro, onchange: (e) => (draft.category = e.target.value) }, ...CATEGORIES.map((c) => el('option', { value: c, selected: c === draft.category }, c)));

    const saveDraft = () => {
      try {
        draft.colorWheel = parseRanges(wheelArea.value, (rest) => { const [color, ...name] = rest; if (!/^#[0-9a-f]{6}$/i.test(color || '')) throw new Error(`Colour "${color}" should look like #ff8800.`); return { color, name: name.join(' ') }; });
        if (!draft.colorWheel.length) draft.colorWheel = null;
        draft.shutter = parseRanges(shutArea.value, (rest) => {
          const mode = rest[0];
          if (!['open', 'closed', 'strobe'].includes(mode)) throw new Error(`Shutter mode "${mode}" should be open, closed or strobe.`);
          const [a, b] = (rest[1] || '1-20').split('-').map(Number);
          return { mode, hzFrom: a, hzTo: b };
        });
        if (!draft.shutter.length) draft.shutter = null;
        const sp = spinIn.value.trim();
        draft.colorWheelSpin = sp ? { from: +sp.split('-')[0], to: +sp.split('-')[1] } : null;
        const saved = app.library.upsert(draft);
        editing = saved.id;
        app.save();
        renderFixtures();
        app.toast(`Saved ${saved.name}.`);
      } catch (e) { app.toast(e.message, true); }
    };

    fill(t, 
      el('h3', {}, 'Fixture types'),
      el('p', {}, 'Each type is a channel layout. The built-in ones are drafts of common layouts and are marked unverified: duplicate one and edit it to match the manual or your Lightkey profile.'),
      list,
      el('div', { class: 'row' },
        el('button', { onclick: () => { const c = structuredClone(p); c.id = `${p.id}-copy-${Date.now().toString(36)}`; c.name = `${p.name} (copy)`; delete c.builtin; editing = app.library.upsert(c).id; app.save(); renderFixtures(); } }, 'Duplicate'),
        el('button', { onclick: importProfile }, 'Import…'),
        el('button', { onclick: () => app.bridge.saveText('Export fixture type', `${p.id}.json`, JSON.stringify(p, null, 2)) }, 'Export…'),
        ro ? null : el('button', { onclick: () => { if (confirm(`Delete ${p.name}?`)) { app.library.remove(p.id); app.save(); editing = null; renderFixtures(); } } }, 'Delete')),
      el('h3', {}, p.name, ' ', el('span', { class: `badge ${p.verified ? '' : 'unv'}` }, p.verified ? 'verified' : 'unverified')),
      p.source ? el('p', { class: 'small' }, p.source) : null,
      ro ? el('p', { class: 'note' }, 'Built-in draft: duplicate it to edit.') : null,
      field('Name', 'name'),
      el('div', { class: 'row' }, el('label', {}, 'Kind'), cat),
      field('Watts', 'watts', 'number'),
      field('Beam angle °', 'beamAngle', 'number'),
      field('Pan range °', 'panRange', 'number'),
      field('Tilt range °', 'tiltRange', 'number'),
      el('div', { class: 'row' }, el('label', {}, 'Verified'), el('input', { type: 'checkbox', checked: !!draft.verified, disabled: ro, onchange: (e) => (draft.verified = e.target.checked) })),
      el('h3', {}, `Channels (${draft.channels.length})`),
      chanRows,
      ro ? null : el('button', { onclick: () => { draft.channels.push({ type: 'ignore' }); drawChannels(); } }, '+ Channel'),
      el('h3', {}, 'Colour wheel'),
      el('p', { class: 'small' }, 'One slot per line: from-to #colour name. Leave empty for RGB fixtures.'),
      wheelArea,
      el('div', { class: 'row' }, el('label', {}, 'Wheel spin range'), spinIn),
      el('h3', {}, 'Shutter / strobe'),
      el('p', { class: 'small' }, 'One range per line: from-to open | closed | strobe slowHz-fastHz.'),
      shutArea,
      ro ? null : el('div', { class: 'row' }, el('button', { class: 'primary', onclick: saveDraft }, 'Save fixture type')),
    );
  }

  function parseRanges(text, rest) {
    return text.split('\n').map((l) => l.trim()).filter(Boolean).map((l) => {
      const [range, ...more] = l.split(/\s+/);
      const [from, to] = range.split('-').map(Number);
      if (!(from >= 0 && to <= 255 && to >= from)) throw new Error(`"${l}": the range should look like 10-19.`);
      return { from, to, ...rest(more) };
    });
  }

  async function importProfile() {
    const r = await app.bridge.openJSON('Import fixture type');
    if (!r) return;
    try {
      const data = JSON.parse(r.text);
      const list = Array.isArray(data) ? data : data.profiles || [data];
      for (const p of list) { const c = { ...p }; delete c.builtin; app.library.upsert(sanitiseProfile(c)); }
      app.save();
      renderFixtures();
      app.toast(`Imported ${list.length} fixture type${list.length > 1 ? 's' : ''}.`);
    } catch (e) { app.toast(e.message, true); }
  }

  // ================= DMX =================
  function renderDmx() {
    const t = $('tab-dmx');
    const cfg = { artnet: true, sacn: true, artnetOffset: 1, ...(app.settings.dmx || {}) };
    const apply = async () => { app.settings.dmx = cfg; app.save(); app.dmxStatus = await app.bridge.dmxConfig(cfg); app.joinUniverses(); renderDmx(); };
    fill(t, 
      el('h3', {}, 'Built-in looks'),
      el('p', { class: 'small' }, 'Preview the stage without Lightkey. A look writes DMX through your patch, the same channels Lightkey would send. While one plays, DMX from Lightkey is not shown.'),
      el('div', { class: 'row looks' }, ...LOOKS.map((l) => el('button', { class: app.looks.look?.id === l.id ? 'on' : '', title: l.note, onclick: () => { app.playLook(l.id); renderDmx(); } }, l.label)),
        el('button', { class: app.looks.active ? '' : 'on', onclick: () => { app.playLook(null); renderDmx(); } }, 'Off (Lightkey)')),
      app.looks.active ? el('p', { class: 'small' }, app.looks.look.note) : null,
      el('h3', {}, 'DMX in'),
      el('p', {}, 'Lightkey drives every fixture here. Point a Lightkey output at this computer, on the universes in the Patch tab.'),
      el('div', { class: 'row' }, el('label', {}, 'Art-Net'), el('input', { type: 'checkbox', checked: cfg.artnet, onchange: (e) => { cfg.artnet = e.target.checked; apply(); } }), el('span', { class: 'small' }, 'UDP 6454')),
      el('div', { class: 'row' }, el('label', {}, 'sACN (E1.31)'), el('input', { type: 'checkbox', checked: cfg.sacn, onchange: (e) => { cfg.sacn = e.target.checked; apply(); } }), el('span', { class: 'small' }, 'UDP 5568, multicast')),
      el('div', { class: 'row' }, el('label', {}, 'Art-Net numbering'),
        el('select', { onchange: (e) => { cfg.artnetOffset = +e.target.value; apply(); } },
          el('option', { value: 1, selected: cfg.artnetOffset === 1 }, 'Art-Net 0 = Universe 1'),
          el('option', { value: 0, selected: cfg.artnetOffset === 0 }, 'Art-Net 1 = Universe 1'))),
      el('p', { class: 'small' }, 'I don\'t know yet whether Lightkey counts Art-Net universes from 0 or 1. If a fixture answers one universe off, flip this.'),
      el('p', { class: 'small' }, 'On one Mac, sACN is the safer choice: multicast reaches every program listening, while a unicast Art-Net packet may go to only one of them.'),
      el('div', { id: 'dmxStatus' }),
      el('h3', {}, 'Selected fixture'),
      el('div', { id: 'dmxFixture' }, el('p', { class: 'small' }, 'Click a fixture name in the Patch tab to watch its channels here.')),
    );
    renderDmxStatus();
  }

  function renderDmxStatus() {
    const box = document.getElementById('dmxStatus');
    if (!box) return;
    const s = app.dmxStatus || {};
    const rows = (s.universes || []).map((u) => el('tr', {}, el('td', {}, u.universe), el('td', {}, u.protocol), el('td', {}, u.source), el('td', {}, `${u.rate}/s`), el('td', {}, u.live ? '●' : '○')));
    fill(box, 
      el('p', { class: 'small' }, `This computer: ${(s.addresses || []).join(', ') || 'no network address'} · listening on ${[s.artnet && 'Art-Net', s.sacn && 'sACN'].filter(Boolean).join(' + ') || 'nothing'}${s.sacnJoined?.length ? ` · sACN universes ${s.sacnJoined.join(', ')}` : ''}`),
      (s.errors || []).length ? el('p', { class: 'note' }, s.errors.join(' · ')) : null,
      rows.length ? el('table', {}, el('thead', {}, el('tr', {}, el('th', {}, 'Univ'), el('th', {}, 'From'), el('th', {}, 'Source'), el('th', {}, 'Rate'), el('th', {}, ''))), el('tbody', {}, ...rows))
        : el('p', { class: 'small' }, 'No DMX received yet.'),
    );
  }

  function updateDmxLive() {
    const box = document.getElementById('dmxFixture');
    if (!box || !app.rig.selected) return;
    const it = app.rig.items.find((x) => x.def.id === app.rig.selected);
    if (!it?.dmx) { fill(box, el('p', { class: 'small' }, `${app.rig.selected}: no DMX for it yet.`)); return; }
    const { vals, entry, profile, decoded } = it.dmx;
    fill(box, 
      el('p', {}, `${it.def.id} · ${profile.name} · U${entry.universe}.${entry.address}`),
      ...profile.channels.map((c, i) => el('div', { class: 'row' },
        el('span', { class: 'small', style: 'width:110px' }, `${entry.address + i} ${c.label || c.type}`),
        el('div', { class: 'dmxbar grow' }, el('div', { style: `width:${(vals[i] / 255) * 100}%` })),
        el('span', { class: 'small', style: 'width:30px;text-align:right' }, vals[i]))),
      el('p', { class: 'small' }, `Intensity ${(it.intensity * 100).toFixed(0)}%${decoded.pan !== null ? ` · pan ${decoded.pan.toFixed(1)}° · tilt ${decoded.tilt.toFixed(1)}°` : ''}`),
    );
  }

  // ================= Video =================
  async function renderVideo() {
    const t = $('tab-video');
    const pj = app.projection;
    const L = pj.layout;
    const src = pj.source;
    const names = pj.projectors.map((p) => p.name);
    const regrid = () => { if (src.kind === 'grid') src.useGrid(L, names); else if (src.kind === 'bloom') app.useBloom(); };
    const num = (label, val, on, attrs = {}) => el('div', { class: 'row' }, el('label', {}, label), el('input', { type: 'number', value: val, ...attrs, onchange: (e) => on(+e.target.value) }));

    // sources
    let cams = [];
    try { cams = (await navigator.mediaDevices?.enumerateDevices?.() || []).filter((d) => d.kind === 'videoinput'); } catch {}
    const sy = await app.bridge.syphon.status();
    const opts = [el('option', { value: 'grid' }, 'Test grid'), el('option', { value: 'bloom' }, 'Round bloom (on the scrim)'), el('option', { value: 'none' }, 'No video')];
    for (const s of sy.servers || []) opts.push(el('option', { value: `syphon:${s.uuid}` }, `Syphon: ${s.app || ''} ${s.name || ''}`.trim()));
    for (const c of cams) opts.push(el('option', { value: `cam:${c.deviceId}` }, `Camera / NDI: ${c.label || 'video input'}`));
    opts.push(el('option', { value: 'file' }, 'Video file…'));
    const srcSel = el('select', { class: 'grow' }, ...opts);
    srcSel.value = ['grid', 'bloom', 'none'].includes(src.kind) ? src.kind : srcSel.value;
    srcSel.onchange = async () => {
      const v = srcSel.value;
      try {
        await app.bridge.syphon.disconnect();
        if (v === 'grid') src.useGrid(L, names);
        else if (v === 'bloom') app.useBloom();
        else if (v === 'none') src.useNone();
        else if (v.startsWith('syphon:')) {
          src.useSyphon(srcSel.selectedOptions[0].textContent);
          const r = await app.bridge.syphon.connect(v.slice(7));
          if (!r.ok) throw new Error(r.error);
        } else if (v.startsWith('cam:')) await src.useCamera(v.slice(4), srcSel.selectedOptions[0].textContent);
        else if (v === 'file') {
          const i = el('input', { type: 'file', accept: 'video/*' });
          i.onchange = () => i.files[0] && src.useFile(i.files[0]);
          i.click();
        }
      } catch (e) { app.toast(e.message, true); src.useGrid(L, names); }
    };

    const tileRows = pj.projectors.map((p, i) => {
      const tl = L.tiles[i] || (L.tiles[i] = { col: 0, row: 0 });
      return el('div', { class: 'row' }, el('label', {}, p.name.split(' · ')[0]),
        el('span', { class: 'small' }, 'column'), el('input', { type: 'number', min: 1, max: L.cols, value: tl.col + 1, onchange: (e) => { tl.col = Math.max(0, Math.min(L.cols - 1, +e.target.value - 1)); regrid(); app.save(); } }),
        el('span', { class: 'small' }, 'row'), el('input', { type: 'number', min: 1, max: L.rows, value: tl.row + 1, onchange: (e) => { tl.row = Math.max(0, Math.min(L.rows - 1, +e.target.value - 1)); regrid(); app.save(); } }));
    });

    // Steer: correct where a projector really is and how it's really aimed.
    const steerBlock = (p, i) => {
      const st = p.steer;
      const set = (k, v) => { pj.steer(i, { [k]: v }); app.save(); };
      const field = (label, k, unit, toUser, fromUser, step) => el('span', { class: 'steer' }, el('span', { class: 'small' }, label),
        el('input', { type: 'number', step, value: +toUser(st[k]).toFixed(2), onchange: (e) => set(k, fromUser(+e.target.value || 0)) }), el('span', { class: 'small' }, unit));
      const IN = 0.0254;
      const inch = (label, k) => field(label, k, '″', (m) => m / IN, (v) => v * IN, 1);
      const deg = (label, k) => field(label, k, '°', (v) => v, (v) => v, 0.1);
      const moved = Object.values(st).some((v) => v);
      return el('div', { class: 'lkbox' },
        el('div', { class: 'row' }, el('b', {}, 'Steer'), el('span', { class: 'small' }, moved ? 'corrected from the stage file' : 'as in the stage file')),
        el('div', { class: 'row wrap' }, inch('right', 'x'), inch('up', 'y'), inch('upstage', 'z')),
        el('div', { class: 'row wrap' }, deg('pan right', 'pan'), deg('tilt up', 'tilt'), deg('roll', 'roll')),
        el('div', { class: 'row' },
          el('button', { class: 'primary', onclick: () => app.startSteering(i) }, 'Steer with keys'),
          el('button', { onclick: () => app.lookThroughProjector(i) }, 'Look through'),
          moved ? el('button', { onclick: () => { pj.steer(i, { x: 0, y: 0, z: 0, pan: 0, tilt: 0, roll: 0 }); app.save(); renderVideo(); } }, 'Reset') : null),
        el('p', { class: 'small' }, 'Move it to where it really hangs, then aim it. Aim adds to the automatic aim at its surfaces. Distances are from the crowd\'s view; upstage is away from the crowd.'));
    };

    const projBlocks = pj.projectors.map((p, i) => {
      const refit = () => { pj.refit(); app.save(); renderVideo(); };
      const fitted = (0.5 / p.tan.x).toFixed(2);
      return el('div', {},
        el('h3', {}, p.name),
        el('div', { class: 'row' }, el('label', {}, 'On'), el('input', { type: 'checkbox', checked: p.enabled, onchange: (e) => { p.enabled = e.target.checked; refit(); } })),
        app.stage.scrim ? el('div', { class: 'row' }, el('label', {}, 'Scrim'),
          el('input', { type: 'checkbox', checked: !!p.target.scrim, onchange: (e) => { p.target.scrim = e.target.checked; refit(); } }),
          el('span', { class: 'small' }, 'across'),
          el('input', { type: 'number', step: 0.05, min: 0, max: 1, value: p.target.span[0], onchange: (e) => { p.target.span[0] = +e.target.value; refit(); } }),
          el('span', { class: 'small' }, 'to'),
          el('input', { type: 'number', step: 0.05, min: 0, max: 1, value: p.target.span[1], onchange: (e) => { p.target.span[1] = +e.target.value; refit(); } })) : null,
        el('div', { class: 'row' }, el('label', {}, 'Sails'),
          el('select', { onchange: (e) => { p.target.sails = e.target.value; refit(); } },
            ...[['all', 'all sails'], ['left', 'left sails'], ['right', 'right sails'], ['none', 'none']].map(([v, l]) => el('option', { value: v, selected: p.target.sails === v }, l)))),
        el('div', { class: 'row' }, el('label', {}, 'DJ table'),
          el('input', { type: 'checkbox', checked: !!p.target.booth, onchange: (e) => { p.target.booth = e.target.checked; refit(); } }),
          el('span', { class: 'small' }, 'map the table\'s front and sides')),
        app.built.membranes?.length ? el('div', { class: 'row' }, el('label', {}, 'Fabric (canopy or walls)'), (() => {
          const sel = el('select', { onchange: (e) => { const v = e.target.value; p.target.membranes = v === 'none' ? false : v === 'all' ? true : v; refit(); } },
            el('option', { value: 'none' }, 'None'), el('option', { value: 'all' }, 'All'), el('option', { value: 'left' }, 'Left half'), el('option', { value: 'right' }, 'Right half'));
          sel.value = p.target.membranes === true ? 'all' : p.target.membranes || 'none';
          return sel;
        })()) : null,
        el('div', { class: 'row' }, el('label', {}, 'Throw ratio'),
          el('input', { type: 'number', step: 0.01, placeholder: fitted, value: p.throwRatio ?? '', onchange: (e) => { p.throwRatio = +e.target.value || null; refit(); } }),
          el('span', { class: 'small' }, p.throwRatio ? 'from you' : `fitted: ${fitted} (blank = fit to the surfaces)`)),
        num('Lumens', p.lumens, (v) => { p.lumens = v || 1; app.save(); }, { step: 100 }),
        steerBlock(p, i),
      );
    });

    fill(t, 
      el('h3', {}, 'Video in'),
      el('p', {}, 'Resolume sends one canvas cut into 1080p outputs, like a video-wall controller. Each projector shows its own tile.'),
      el('div', { class: 'row' }, el('label', {}, 'Source'), srcSel, el('button', { title: 'Look again for Syphon servers', onclick: async () => { await app.bridge.syphon.refresh(); renderVideo(); } }, '↻')),
      sy.available ? null : el('p', { class: 'small' }, sy.error || 'Syphon is not available.'),
      el('p', { class: 'small' }, 'Syphon: set Resolume\'s output to Syphon (same Mac). NDI: run NDI Virtual Input and pick it here as a camera. If Resolume was already running and its Syphon server doesn\'t show, press ↻.'),
      el('div', { class: 'row' }, el('label', {}, 'Flip vertically'), el('input', { type: 'checkbox', checked: pj.flipY, onchange: (e) => (pj.flipY = e.target.checked) })),
      el('h3', {}, 'Canvas'),
      num('Width', L.width, (v) => { L.width = v; regrid(); app.save(); }, { step: 1920 }),
      num('Height', L.height, (v) => { L.height = v; regrid(); app.save(); }, { step: 1080 }),
      num('Columns', L.cols, (v) => { L.cols = Math.max(1, v); regrid(); app.save(); renderVideo(); }, { min: 1, max: 4 }),
      num('Rows', L.rows, (v) => { L.rows = Math.max(1, v); regrid(); app.save(); renderVideo(); }, { min: 1, max: 4 }),
      el('p', { class: 'small' }, `Each output: ${Math.round(L.width / L.cols)} × ${Math.round(L.height / L.rows)}`),
      ...tileRows,
      pj.projectors.length ? null : el('p', { class: 'note' }, 'This stage has no projectors.'),
      ...projBlocks,
      pj.projectors.length ? el('div', { class: 'row' }, el('button', { onclick: () => app.exportMasks() }, 'Export masks for Resolume…')) : null,
      el('p', { class: 'small' }, 'Masks: each projector\'s 1080p view with its surfaces in white, plus the whole canvas with the masks in their tiles. Without real throw ratios, each lens is fitted to its surfaces.'),
    );
  }

  // ================= View =================
  function renderView() {
    const t = $('tab-view');
    const v = app.view;
    const slider = (label, key, min, max, step) => el('div', { class: 'row' }, el('label', {}, label),
      el('input', { type: 'range', min, max, step, value: v[key], class: 'grow', oninput: (e) => { v[key] = +e.target.value; app.applyView(); app.save(); } }));
    const check = (label, key) => el('div', { class: 'row' }, el('label', {}, label),
      el('input', { type: 'checkbox', checked: !!v[key], onchange: (e) => { v[key] = e.target.checked; app.applyView(); app.save(); } }));
    fill(t, 
      el('h3', {}, 'Atmosphere and levels'),
      slider('Haze', 'haze', 0, 1, 0.01),
      slider('Fixture level', 'fixtureLevel', 0, 3, 0.01),
      slider('Beam level', 'beamLevel', 0, 3, 0.01),
      slider('Projector level', 'projectorLevel', 0, 3, 0.01),
      slider('Exposure', 'exposure', 0.2, 3, 0.01),
      el('p', { class: 'small' }, 'Brightness is not calibrated to real lux: the levels set how fixtures and projection compare on screen.'),
      el('h3', {}, 'Show'),
      check('Halos at sources', 'halos'),
      check('Wash beams in haze', 'washBeams'),
      check('Fixture bodies', 'showBodies'),
      check('Crowd', 'crowd'),
      check('House lights', 'houseLights'),
      check('Shadows', 'shadows'),
      slider('DJ glow', 'djGlow', 0, 1, 0.01),
      el('div', { class: 'row' }, el('label', {}, 'DJ table'),
        el('select', { onchange: (e) => app.setBooth(e.target.value) },
          ...BOOTHS.map((b) => el('option', { value: b.id, selected: (v.booth || 'classic') === b.id }, b.label)))),
      el('h3', {}, 'Background'),
      el('div', { class: 'row' }, el('label', {}, 'Surroundings'),
        el('select', { onchange: (e) => app.setBackground(e.target.value) },
          ...BACKGROUNDS.map((b) => el('option', { value: b.id, selected: v.background === b.id }, b.label)))),
      slider('Background level', 'bgLevel', 0, 2, 0.01),
      el('p', { class: 'small' }, 'Forest, desert, warehouse and beach are simple 3D surroundings at night: your fixtures and projectors light them. Background level is the moonlight on them.'),
      el('div', { class: 'row' }, el('label', {}, '360° photo'),
        el('button', { onclick: () => app.chooseBackgroundPhoto() }, v.bgPhoto ? 'Change…' : 'Load…'),
        v.bgPhoto ? el('button', { onclick: () => app.clearBackgroundPhoto() }, 'Remove') : null),
      v.bgPhoto ? el('p', { class: 'small' }, app.bgPhotoName || v.bgPhoto.split(/[\\/]/).pop()) : null,
      v.bgPhoto ? slider('Photo level', 'bgPhotoLevel', 0, 1, 0.01) : null,
      el('p', { class: 'small' }, 'A 360° photo replaces the sky. Use an equirectangular panorama (twice as wide as it is tall). It is a flat backdrop: fixtures do not light it.'),
      el('h3', {}, 'Quality'),
      el('div', { class: 'row' }, el('label', {}, 'Render'),
        el('select', { onchange: (e) => { v.quality = e.target.value; app.applyView(); app.save(); } },
          ...[['low', 'Low (for an 8 GB Mac running Resolume)'], ['medium', 'Medium'], ['high', 'High (Retina)']].map(([k, l]) => el('option', { value: k, selected: v.quality === k }, l)))),
      el('h3', {}, 'App'),
      el('div', { class: 'row' }, el('label', {}, 'Version'), el('span', { id: 'appVersion' }, app.appInfo ? app.appInfo.version : '…'),
        el('span', { class: 'small' }, app.appInfo ? (app.appInfo.packaged ? '(installed app)' : '(running from source)') : '')),
      el('div', { class: 'row' }, el('button', { class: 'primary', onclick: () => app.bridge.updates.check({ interactive: true }) }, 'Check for updates'),
        el('span', { class: 'small' }, updateLine())),
      el('div', { class: 'row' }, el('label', {}, 'Check when the app opens'),
        el('input', { type: 'checkbox', checked: app.settings.autoUpdateCheck !== false, onchange: (e) => { app.settings.autoUpdateCheck = e.target.checked; app.save(); } })),
    );
  }

  function updateLine() {
    const u = app.updateInfo;
    if (!u) return '';
    if (u.error) return `Last check failed: ${u.error}`;
    if (u.available) return u.mode === 'source' ? `${u.behind} new change${u.behind > 1 ? 's' : ''} on ${u.branch}` : `${u.version} is available`;
    return 'Up to date';
  }

  // ================= Record =================
  // Three cameras, three files, one song: every file gets the same audio input and they all start together.
  const rec = { meterRaf: 0 };
  async function renderRecord() {
    const t = $('tab-record');
    const r = app.recorder;
    const cfg = (app.settings.record ||= { views: ['live', 'foh', 'close'], size: '1080', fps: 30, audioDeviceId: '', folder: '' });
    if (!cfg.folder) cfg.folder = await app.bridge.defaultRecordFolder();
    const saveCfg = () => app.save();

    if (r.active) {
      const files = r.outputs.map((o, k) => el('li', { class: 'small' }, `View ${k + 1}: ${o.label} → ${o.name}`));
      const time = el('div', { class: 'rec-time' }, fmt(r.elapsed()));
      const rate = el('div', { class: 'small' }, '');
      const meter = el('div', { class: 'meter' }, el('div'));
      fill(t,
        el('h3', {}, 'Recording'),
        time,
        rate,
        el('div', { class: 'row' }, el('label', {}, 'Audio'), meter),
        el('ul', {}, ...files),
        el('p', { class: 'small' }, `Saving to ${r.folder}`),
        el('button', { class: 'primary', onclick: () => app.stopRecording() }, '■ Stop recording'),
        el('p', { class: 'small' }, 'You can keep walking or flying: "My view" follows you. The screen shows all three views while recording.'),
      );
      runMeter(meter, time, rate);
      return;
    }

    let devices = [];
    let audioErr = null;
    try { devices = await app.recorder.listAudioInputs(); } catch (e) { audioErr = e.message; }
    if (cfg.audioDeviceId && !devices.some((d) => d.id === cfg.audioDeviceId)) cfg.audioDeviceId = '';
    if (cfg.audioDeviceId) app.recorder.openAudio(cfg.audioDeviceId).catch((e) => app.toast(`Audio input: ${e.message}`, true));

    const viewSel = (k) => el('div', { class: 'row' }, el('label', {}, `View ${k + 1}`),
      el('select', { class: 'grow', onchange: (e) => { cfg.views[k] = e.target.value; saveCfg(); } },
        ...VIEW_CHOICES.map((v) => el('option', { value: v.id, selected: cfg.views[k] === v.id }, v.label))));
    const meter = el('div', { class: 'meter' }, el('div'));
    const audioSel = el('select', { class: 'grow', onchange: async (e) => {
      cfg.audioDeviceId = e.target.value; saveCfg();
      try { if (cfg.audioDeviceId) await app.recorder.openAudio(cfg.audioDeviceId); else app.recorder.closeAudio(); }
      catch (err) { app.toast(`Audio input: ${err.message}`, true); }
    } },
      el('option', { value: '', selected: !cfg.audioDeviceId }, 'No audio'),
      ...devices.map((d) => el('option', { value: d.id, selected: cfg.audioDeviceId === d.id }, d.label)));
    const last = app.lastRecording;

    fill(t,
      el('h3', {}, 'Three views'),
      el('p', { class: 'small' }, 'Each view is saved as its own video file. All three start on the same frame with the same audio, so they line up when you cut between them.'),
      viewSel(0), viewSel(1), viewSel(2),
      el('h3', {}, 'Song (Mac audio input)'),
      el('div', { class: 'row' }, el('label', {}, 'Input'), audioSel, el('button', { onclick: renderRecord, title: 'Look for audio inputs again' }, '↻')),
      el('div', { class: 'row' }, el('label', {}, 'Level'), meter),
      audioErr ? el('p', { class: 'note' }, `Could not list audio inputs: ${audioErr}. Allow microphone access for Twin Wave Previz in System Settings › Privacy & Security › Microphone.`) : null,
      el('p', { class: 'small' }, 'To record the song your DJ software or Resolume is playing on this Mac, send it to a loopback device such as BlackHole 2ch (free) and choose that here. An audio interface input works too. Lightkey keeps driving the lights live while you record.'),
      el('h3', {}, 'Files'),
      el('div', { class: 'row' }, el('label', {}, 'Size'),
        el('select', { onchange: (e) => { cfg.size = e.target.value; saveCfg(); } },
          el('option', { value: '1080', selected: cfg.size === '1080' }, '1920 × 1080'),
          el('option', { value: '720', selected: cfg.size === '720' }, '1280 × 720 (lighter on an 8 GB Mac)'))),
      el('div', { class: 'row' }, el('label', {}, 'Frame rate'),
        el('select', { onchange: (e) => { cfg.fps = +e.target.value; saveCfg(); } },
          ...[24, 30, 60].map((f) => el('option', { value: f, selected: cfg.fps === f }, `${f} fps`)))),
      el('div', { class: 'row' }, el('label', {}, 'Folder'), el('span', { class: 'small grow' }, cfg.folder || 'none chosen'),
        el('button', { onclick: async () => { const d = await app.bridge.chooseFolder('Folder for recordings'); if (d) { cfg.folder = d; saveCfg(); renderRecord(); } } }, 'Choose…')),
      formatLine(),
      el('p', { class: 'small' }, 'The app draws all three views every frame, so the frame rate drops while recording. If the FPS pill falls well below the frame rate chosen here, pick 720p or set Quality to Low in the View tab.'),
      el('button', { class: 'primary', onclick: () => app.startRecording({ views: cfg.views, audioDeviceId: cfg.audioDeviceId, size: cfg.size, fps: cfg.fps, folder: cfg.folder }) }, '● Start recording'),
      last ? el('div', {},
        el('h3', {}, 'Last recording'),
        el('p', { class: 'small' }, `${fmt(last.seconds)} · ${last.format} · recorded at ${last.fps.toFixed(0)} fps`),
        el('ul', {}, ...last.files.map((f) => el('li', { class: 'small' }, `${f.name} · ${(f.bytes / 1e6).toFixed(1)} MB${f.error ? ` · ${f.error}` : ''}`))),
        el('button', { onclick: () => app.bridge.showInFolder(last.folder, last.files[0]?.name) }, 'Show in Finder')) : null,
    );
    runMeter(meter, null);
  }

  function formatLine() {
    const t = pickVideoType();
    if (!t) return el('p', { class: 'note' }, 'Video recording is not available in this build.');
    return el('p', { class: t.quicktime ? 'small' : 'note' }, `Format: ${t.label}.${t.quicktime ? '' : ' QuickTime may not play these files (or their sound); VLC does, and so can HandBrake or ffmpeg to convert them.'}`);
  }

  function runMeter(meter, time, rate) {
    cancelAnimationFrame(rec.meterRaf);
    const bar = meter.firstChild;
    const loop = () => {
      if (!meter.isConnected) return;
      bar.style.width = `${Math.round(app.recorder.level() * 100)}%`;
      if (time) time.textContent = fmt(app.recorder.elapsed());
      if (rate) {
        const f = app.recorder.recordedFps();
        rate.textContent = f ? `Recording at ${f.toFixed(0)} of ${app.recorder.fps} fps` : '';
        rate.className = f && f < app.recorder.fps * 0.8 ? 'note' : 'small';
      }
      rec.meterRaf = requestAnimationFrame(loop);
    };
    loop();
  }

  function fmt(sec) {
    const m = Math.floor(sec / 60), s = Math.floor(sec % 60);
    return `${m}:${String(s).padStart(2, '0')}`;
  }

  fillStages();
  renderStage();
}
