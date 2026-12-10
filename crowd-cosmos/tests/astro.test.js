const test = require('node:test');
const assert = require('node:assert');
const Astro = require('../public/shared/astro.js');

const near = (actual, expected, tol, msg) => {
  const diff = Math.abs(Astro.separation(actual, expected));
  assert.ok(diff <= tol, `${msg}: got ${actual.toFixed(3)}, expected ${expected} (±${tol}), off by ${diff.toFixed(3)}`);
};

test('Sun true longitude at J2000 is ~280.37° (mean longitude is 280.46°)', () => {
  near(Astro.position('Sun', new Date(Date.UTC(2000, 0, 1, 12))).lon, 280.37, 0.03, 'Sun J2000');
});

test('new and full moons line up with published times', () => {
  // 2024-01-11 11:57 UTC new moon, 2024-01-25 17:54 UTC full moon (USNO).
  near(Astro.moonPhase(new Date(Date.UTC(2024, 0, 11, 11, 57))).elongation, 0, 0.6, 'new moon');
  near(Astro.moonPhase(new Date(Date.UTC(2024, 0, 25, 17, 54))).elongation, 180, 0.6, 'full moon');
  // 2026-12-24 01:28 UTC full moon.
  near(Astro.moonPhase(new Date(Date.UTC(2026, 11, 24, 1, 28))).elongation, 180, 0.6, 'full moon 2026');
  assert.strictEqual(Astro.moonPhase(new Date(Date.UTC(2024, 0, 25, 17, 54))).name, 'Full Moon');
});

test('Jupiter-Saturn great conjunction, 2020-12-21', () => {
  const t = new Date(Date.UTC(2020, 11, 21, 18));
  const j = Astro.position('Jupiter', t).lon;
  const s = Astro.position('Saturn', t).lon;
  near(j, 300.3, 0.4, 'Jupiter');
  near(s, 300.3, 0.4, 'Saturn');
  assert.ok(Astro.separation(j, s) < 0.3);
});

test('Mars at opposition, 2020-10-13', () => {
  const t = new Date(Date.UTC(2020, 9, 13, 23));
  const sep = Astro.separation(Astro.position('Mars', t).lon, Astro.position('Sun', t).lon);
  assert.ok(Math.abs(sep - 180) < 1, `sep ${sep}`);
});

test('Mercury retrograde is detected (2024-04-10, stationed 2024-04-01)', () => {
  const ch = Astro.chart(new Date(Date.UTC(2024, 3, 10)));
  assert.strictEqual(ch.Mercury.retrograde, true);
  assert.strictEqual(Astro.chart(new Date(Date.UTC(2024, 4, 10))).Mercury.retrograde, false);
});

test('sunrise and sunset in Los Angeles, 2026-06-21', () => {
  // Published: sunrise 05:42 PDT (12:42 UTC), sunset 20:08 PDT (03:08 UTC next day).
  const lat = 34.0522, lon = -118.2437;
  const ev = Astro.riseSet('Sun', new Date(Date.UTC(2026, 5, 21, 19)), lat, lon);
  const rise = ev.find((e) => e.type === 'rise' && e.time.getUTCDate() === 21);
  const set = ev.find((e) => e.type === 'set' && e.time.getUTCDate() === 22);
  const mins = (d) => d.getUTCHours() * 60 + d.getUTCMinutes();
  assert.ok(Math.abs(mins(rise.time) - (12 * 60 + 42)) <= 3, `rise ${rise.time.toISOString()}`);
  assert.ok(Math.abs(mins(set.time) - (3 * 60 + 8)) <= 3, `set ${set.time.toISOString()}`);
});

test('planetary hour: first hour after sunrise is ruled by the day ruler', () => {
  const lat = 34.0522, lon = -118.2437;
  // Sunday 2026-06-21, about 20 minutes after sunrise.
  const h = Astro.planetaryHour(new Date(Date.UTC(2026, 5, 21, 13, 2)), lat, lon);
  assert.strictEqual(h.dayRuler, 'Sun');
  assert.strictEqual(h.hourNumber, 0);
  assert.strictEqual(h.ruler, 'Sun');
  assert.strictEqual(h.isDay, true);
  // Second hour of Sunday is Venus (Chaldean order).
  const h2 = Astro.planetaryHour(new Date(h.end.getTime() + 60000), lat, lon);
  assert.strictEqual(h2.ruler, 'Venus');
});

test('sun signs from birthdays', () => {
  assert.strictEqual(Astro.SIGNS[Astro.sunSignFor(3, 25)], 'Aries');
  assert.strictEqual(Astro.SIGNS[Astro.sunSignFor(7, 4)], 'Cancer');
  assert.strictEqual(Astro.SIGNS[Astro.sunSignFor(12, 25)], 'Capricorn');
  assert.strictEqual(Astro.SIGNS[Astro.sunSignFor(2, 1)], 'Aquarius');
  assert.strictEqual(Astro.SIGNS[Astro.sunSignFor(10, 31)], 'Scorpio');
});

test('aspects find the great conjunction', () => {
  const ch = Astro.chart(new Date(Date.UTC(2020, 11, 21, 18)));
  const asp = Astro.aspects(ch);
  assert.ok(asp.some((a) => a.a === 'Jupiter' && a.b === 'Saturn' && a.type === 'conjunction'));
});
