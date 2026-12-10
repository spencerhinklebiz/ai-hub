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
];

(async () => {
  const show = createShow({ port: 0, host: '127.0.0.1', quiet: true, record: false, controlKey: 'shots' });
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
  } finally {
    await browser.close();
    await show.close();
  }
  if (errors.length) { console.error('ERRORS:\n' + errors.join('\n')); process.exit(1); }
  console.log('no page errors');
})();
