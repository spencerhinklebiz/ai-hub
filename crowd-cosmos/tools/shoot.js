#!/usr/bin/env node
// Renders every screen mode with the built-in demo crowd and saves screenshots.
// Fails (exit 1) if any page logs an error. Usage: node tools/shoot.js [outDir] [only-these,pages]
const path = require('path');
const fs = require('fs');
const { chromium, devices } = require('playwright');
const { createShow } = require('../server.js');

const out = path.resolve(process.argv[2] || path.join(__dirname, '..', 'shots'));
const only = process.argv[3] ? process.argv[3].split(',') : null;
fs.mkdirSync(out, { recursive: true });

const PAGES = [
  ['crowd', '/screen?demo=80&mode=crowd&ui=1', 5000],
  ['sky', '/screen?demo=40&mode=sky&ui=1', 3000],
  ['sky-timelapse', '/screen?demo=40&mode=sky&speed=86400&ui=0', 4000],
  ['heart', '/screen?demo=60&mode=heart', 4000],
  ['constellations', '/screen?demo=90&mode=constellations', 9000],
  ['moon', '/screen?demo=60&mode=moon&time=2026-12-24T06:30:00Z', 3000],
  ['moon-day', '/screen?demo=60&mode=moon&time=2026-12-20T21:00:00Z', 3000],
  ['chant', '/screen?demo=70&mode=chant', 5000],
  ['signs', '/screen?demo=120&mode=signs', 3000],
  ['replay-poster', '/replay?demo=1&view=poster', 2500],
  ['replay-lapse', '/replay?demo=1&view=lapse', 4000],
  ['control', '/control?key=shots', 1500],
  ['lights', '/screen?demo=400&mode=lights&cueMs=4000', 6500],
  ['lights-vote', '/screen?demo=400&mode=lights&cueMs=3000', 14500],
  ['words', '/screen?demo=40&mode=words', 6000],
  ['desk-lights', '/lights?key=shots', 2500],
  ['desk-texts', '/texts?key=shots', 2000],
  ['desk-mapper', '/mapper?key=shots', 1500],
  ['desk-beacon', '/beacon?key=shots', 1500],
  ['desk-sections', '/sections?key=shots', 2500],
];

// Two phones join from section QR codes and run through the light show, the moments and text-in.
async function phoneLights(browser, base, show, errors) {
  const phones = [];
  for (const [i, z] of [[0, '0.0.2.2&zn=Front%20left'], [1, '1.1.2.2&zn=Back%20right']]) {
    const ctx = await browser.newContext({ ...devices['iPhone 13'] });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => errors.push(`phone-lights ${i}: ${e.message}`));
    await page.goto(`${base}/?z=${z}`);
    await page.click('#join');
    phones.push({ ctx, page });
  }
  const [a, b] = phones.map((p) => p.page);
  await a.waitForTimeout(900);
  const L = show.lights;
  const color = async (page) => page.evaluate(() => { const c = document.getElementById('lightCanvas').getContext('2d').getImageData(10, 10, 1, 1).data; return [c[0], c[1], c[2]]; });
  L.setCue({ fx: 'solid', color: '#ff0000', label: 'Red' });
  await a.waitForTimeout(700);
  if (!(await a.isVisible('#lightLayer'))) errors.push('phone-lights: the light layer did not appear');
  const red = await color(a);
  if (!(red[0] > 200 && red[1] < 40)) errors.push(`phone-lights: expected red, got ${red}`);
  await a.screenshot({ path: path.join(path.resolve(process.argv[2] || 'shots'), 'phone-light-red.png') });
  // A wave front to back: at some moment the front phone is lit while the back one is dark.
  L.setCue({ fx: 'wave', color: '#ffffff', color2: '#000000', dir: 'fb', period: 2, width: 0.15 });
  let differ = false;
  for (let k = 0; k < 20 && !differ; k++) { await a.waitForTimeout(100); const [ca, cb] = await Promise.all([color(a), color(b)]); if (Math.abs(ca[0] - cb[0]) > 150) differ = true; }
  if (!differ) errors.push('phone-lights: front and back phones never differed during a wave');
  L.setCue({ fx: 'lighter', color: '#ff9a3c', label: 'Lighters up' });
  await a.waitForTimeout(600);
  await a.screenshot({ path: path.join(path.resolve(process.argv[2] || 'shots'), 'phone-light-lighter.png') });
  // Vote.
  L.startVote({ question: 'Red or blue?', seconds: 30, options: [{ label: 'Red', color: '#ff5f6d' }, { label: 'Blue', color: '#4a9bff' }] });
  await a.waitForTimeout(500);
  await a.click('#voteOpts button:nth-child(2)');
  await b.click('#voteOpts button:nth-child(2)');
  await a.waitForTimeout(500);
  await a.screenshot({ path: path.join(path.resolve(process.argv[2] || 'shots'), 'phone-vote.png') });
  const tally = L.tally();
  if (!tally || tally[1] !== 2) errors.push(`phone-lights: vote tally ${tally}`);
  L.endVote();
  // Golden ticket (only two phones: one of them wins).
  const g = L.pickGolden('Come to the merch table');
  await a.waitForTimeout(500);
  const winner = (await a.isVisible('.golden')) ? a : b;
  if (!(await winner.textContent('#overlay')).includes(g.code)) errors.push('phone-lights: golden ticket code not shown');
  await winner.screenshot({ path: path.join(path.resolve(process.argv[2] || 'shots'), 'phone-golden.png') });
  await winner.click('#gClose');
  // Duet.
  L.startDuets(1);
  await a.waitForTimeout(500);
  await a.screenshot({ path: path.join(path.resolve(process.argv[2] || 'shots'), 'phone-duet.png') });
  await a.click('#dFound'); await b.click('#dFound');
  await a.waitForTimeout(500);
  if (!(await a.textContent('#overlay')).includes('You found each other')) errors.push('phone-lights: duet did not complete');
  await a.click('#dClose');
  // Send a word; approve it; it reaches the texts desk and back as a banner on phones.
  await b.click('#sHide').catch(() => {});
  await b.evaluate(() => { document.getElementById('sheet').classList.add('hidden'); document.getElementById('wordBox').classList.remove('hidden'); });
  await b.fill('#wordText', 'we love the moon');
  await b.click('#wordSend');
  await b.waitForTimeout(400);
  const pend = show.texts.pending.find((m) => m.text === 'we love the moon');
  if (!pend) errors.push('phone-lights: the word did not reach the texts desk');
  else show.texts.approve(pend.id, ['phones', 'screen']);
  await a.waitForTimeout(500);
  if (!(await a.isVisible('#banner'))) errors.push('phone-lights: the approved text did not pop up on the other phone');
  await a.screenshot({ path: path.join(path.resolve(process.argv[2] || 'shots'), 'phone-text-banner.png') });
  // Keepsake.
  L.sendKeepsakes('Night one', { name: 'Los Angeles' }, false);
  await a.waitForTimeout(800);
  if (!(await a.isVisible('#overlay img'))) errors.push('phone-lights: keepsake poster not shown');
  await a.screenshot({ path: path.join(path.resolve(process.argv[2] || 'shots'), 'phone-keepsake.png') });
  for (const p of phones) await p.ctx.close();
  console.log('shot phone-lights');
}

(async () => {
  const show = createShow({ port: 0, host: '127.0.0.1', quiet: true, record: false, controlKey: 'shots', artnet: false });
  await show.listen();
  const base = `http://127.0.0.1:${show.server.address().port}`;
  const browser = await chromium.launch();
  const errors = [];
  try {
    for (const [name, url, wait] of PAGES) {
      if (only && !only.includes(name)) continue;
      const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1 });
      page.on('pageerror', (e) => errors.push(`${name}: ${e.message}`));
      page.on('console', (m) => { if (m.type() === 'error') errors.push(`${name}: ${m.text()}`); });
      await page.goto(base + url);
      await page.waitForTimeout(wait);
      await page.screenshot({ path: path.join(out, `${name}.png`) });
      await page.close();
      console.log('shot', name);
    }
    const EARTH = [
      ['earth-index', '/earth/?sim=1', 6000],
      ['earth-weather', '/earth/weather.html?sim=1', 6000],
      ['earth-quakes', '/earth/quakes.html?sim=1', 5000],
      ['earth-tides', '/earth/tides.html?sim=1', 7000],
      ['earth-aurora', '/earth/aurora.html?sim=1', 4000],
      ['earth-flock', '/earth/flock.html?sim=1', 7000],
      ['earth-wiki', '/earth/wiki.html?sim=1', 7000],
      // Without ?sim=1 the piece tries the real feed first; here it is blocked, so this checks the fallback.
      ['earth-quakes-fallback', '/earth/quakes.html', 12000],
    ];
    for (const [name, extra, wait] of EARTH) {
      if (only && !only.includes(name)) continue;
      const page = await browser.newPage({ viewport: { width: 1600, height: 900 } });
      page.on('pageerror', (e) => errors.push(`${name}: ${e.message}`));
      await page.goto(base + extra);
      await page.waitForTimeout(wait);
      if (name.endsWith('fallback')) {
        const badge = await page.textContent('.e-badge');
        if (!/Simulated|Live/.test(badge)) errors.push(`${name}: badge still says "${badge}"`);
        console.log(`  ${name} badge: ${badge.trim()}`);
      }
      await page.screenshot({ path: path.join(out, `${name}.png`) });
      await page.close();
      console.log('shot', name);
    }
    if (!only || only.includes('phone')) {
      const ctx = await browser.newContext({ ...devices['iPhone 13'] });
      const page = await ctx.newPage();
      page.on('pageerror', (e) => errors.push(`phone: ${e.message}`));
      await page.goto(base + '/');
      await page.selectOption('#month', '8');
      await page.selectOption('#day', '10');
      await page.click('#map', { position: { x: 120, y: 60 } });
      await page.screenshot({ path: path.join(out, 'phone-welcome.png') });
      await page.click('#join');
      await page.waitForTimeout(800);
      await page.click('#pad', { position: { x: 150, y: 200 } });
      await page.waitForTimeout(150);
      await page.screenshot({ path: path.join(out, 'phone-live.png') });
      // Switch the show to star signs: the phone should light up for Leo.
      show.setMode('signs');
      await page.waitForTimeout(1200);
      await page.screenshot({ path: path.join(out, 'phone-sign.png') });
      const flashed = await page.isVisible('#flash');
      if (!flashed) errors.push('phone: the star-sign flash did not appear for a Leo during the signs moment');
      await ctx.close();
      console.log('shot phone');
    }
    if (!only || only.includes('phone-lights')) await phoneLights(browser, base, show, errors);
  } finally {
    await browser.close();
    await show.close();
  }
  if (errors.length) { console.error('ERRORS:\n' + errors.join('\n')); process.exit(1); }
  console.log('no page errors');
})();
