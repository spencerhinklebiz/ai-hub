// Low-precision ephemeris (after Paul Schlyter, "How to compute planetary positions").
// Geocentric ecliptic longitudes of date (tropical zodiac), good to roughly 1-2 arcminutes
// for the Sun and Moon and a few arcminutes for the planets over 1900-2100.
// Works in the browser (window.Astro) and in Node (module.exports).
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.Astro = api;
})(typeof self !== 'undefined' ? self : this, function () {
  const RAD = Math.PI / 180;
  const DEG = 180 / Math.PI;
  const rev = (x) => ((x % 360) + 360) % 360;
  const sind = (x) => Math.sin(x * RAD);
  const cosd = (x) => Math.cos(x * RAD);
  const atan2d = (y, x) => Math.atan2(y, x) * DEG;

  const SIGNS = ['Aries', 'Taurus', 'Gemini', 'Cancer', 'Leo', 'Virgo',
    'Libra', 'Scorpio', 'Sagittarius', 'Capricorn', 'Aquarius', 'Pisces'];
  const SIGN_GLYPHS = ['♈', '♉', '♊', '♋', '♌', '♍', '♎', '♏', '♐', '♑', '♒', '♓'];
  const ELEMENTS = ['fire', 'earth', 'air', 'water'];

  const BODIES = ['Sun', 'Moon', 'Mercury', 'Venus', 'Mars', 'Jupiter', 'Saturn', 'Uranus', 'Neptune'];
  const GLYPHS = { Sun: '☉', Moon: '☽', Mercury: '☿', Venus: '♀', Mars: '♂', Jupiter: '♃', Saturn: '♄', Uranus: '♅', Neptune: '♆' };

  // Days since 2000 Jan 0.0 UT (Schlyter's day number).
  function dayNumber(date) {
    return date.getTime() / 86400000 + 2440587.5 - 2451543.5;
  }

  function elements(body, d) {
    switch (body) {
      case 'Sun': return { N: 0, i: 0, w: 282.9404 + 4.70935e-5 * d, a: 1, e: 0.016709 - 1.151e-9 * d, M: 356.0470 + 0.9856002585 * d };
      case 'Moon': return { N: 125.1228 - 0.0529538083 * d, i: 5.1454, w: 318.0634 + 0.1643573223 * d, a: 60.2666, e: 0.0549, M: 115.3654 + 13.0649929509 * d };
      case 'Mercury': return { N: 48.3313 + 3.24587e-5 * d, i: 7.0047 + 5.0e-8 * d, w: 29.1241 + 1.01444e-5 * d, a: 0.387098, e: 0.205635 + 5.59e-10 * d, M: 168.6562 + 4.0923344368 * d };
      case 'Venus': return { N: 76.6799 + 2.4659e-5 * d, i: 3.3946 + 2.75e-8 * d, w: 54.891 + 1.38374e-5 * d, a: 0.72333, e: 0.006773 - 1.302e-9 * d, M: 48.0052 + 1.6021302244 * d };
      case 'Mars': return { N: 49.5574 + 2.11081e-5 * d, i: 1.8497 - 1.78e-8 * d, w: 286.5016 + 2.92961e-5 * d, a: 1.523688, e: 0.093405 + 2.516e-9 * d, M: 18.6021 + 0.5240207766 * d };
      case 'Jupiter': return { N: 100.4542 + 2.76854e-5 * d, i: 1.303 - 1.557e-7 * d, w: 273.8777 + 1.64505e-5 * d, a: 5.20256, e: 0.048498 + 4.469e-9 * d, M: 19.895 + 0.0830853001 * d };
      case 'Saturn': return { N: 113.6634 + 2.3898e-5 * d, i: 2.4886 - 1.081e-7 * d, w: 339.3939 + 2.97661e-5 * d, a: 9.55475, e: 0.055546 - 9.499e-9 * d, M: 316.967 + 0.0334442282 * d };
      case 'Uranus': return { N: 74.0005 + 1.3978e-5 * d, i: 0.7733 + 1.9e-8 * d, w: 96.6612 + 3.0565e-5 * d, a: 19.18171 - 1.55e-8 * d, e: 0.047318 + 7.45e-9 * d, M: 142.5905 + 0.011725806 * d };
      case 'Neptune': return { N: 131.7806 + 3.0173e-5 * d, i: 1.77 - 2.55e-7 * d, w: 272.8461 - 6.027e-6 * d, a: 30.05826 + 3.313e-8 * d, e: 0.008606 + 2.15e-9 * d, M: 260.2471 + 0.005995147 * d };
      default: throw new Error('unknown body ' + body);
    }
  }

  function kepler(M, e) {
    M = rev(M);
    let E = M + DEG * e * sind(M) * (1 + e * cosd(M));
    for (let k = 0; k < 10; k++) {
      const dE = (E - DEG * e * sind(E) - M) / (1 - e * cosd(E));
      E -= dE;
      if (Math.abs(dE) < 1e-6) break;
    }
    return E;
  }

  // Heliocentric (or for the Moon, geocentric) ecliptic rectangular coordinates.
  function orbitXYZ(el) {
    const E = kepler(el.M, el.e);
    const xv = el.a * (cosd(E) - el.e);
    const yv = el.a * (Math.sqrt(1 - el.e * el.e) * sind(E));
    const v = atan2d(yv, xv);
    const r = Math.sqrt(xv * xv + yv * yv);
    const vw = v + el.w;
    return {
      x: r * (cosd(el.N) * cosd(vw) - sind(el.N) * sind(vw) * cosd(el.i)),
      y: r * (sind(el.N) * cosd(vw) + cosd(el.N) * sind(vw) * cosd(el.i)),
      z: r * (sind(vw) * sind(el.i)),
      r,
    };
  }

  function sunPosition(d) {
    const el = elements('Sun', d);
    const E = kepler(el.M, el.e);
    const xv = cosd(E) - el.e;
    const yv = Math.sqrt(1 - el.e * el.e) * sind(E);
    const v = atan2d(yv, xv);
    const r = Math.sqrt(xv * xv + yv * yv);
    const lon = rev(v + el.w);
    return { lon, lat: 0, r, x: r * cosd(lon), y: r * sind(lon), M: el.M, L: rev(el.M + el.w) };
  }

  function moonPosition(d) {
    const el = elements('Moon', d);
    const p = orbitXYZ(el);
    let lon = atan2d(p.y, p.x);
    let lat = atan2d(p.z, Math.sqrt(p.x * p.x + p.y * p.y));
    const sun = sunPosition(d);
    const Ms = sun.M, Mm = el.M;
    const Ls = sun.L, Lm = rev(el.M + el.w + el.N);
    const D = Lm - Ls, F = Lm - el.N;
    lon += -1.274 * sind(Mm - 2 * D) + 0.658 * sind(2 * D) - 0.186 * sind(Ms)
      - 0.059 * sind(2 * Mm - 2 * D) - 0.057 * sind(Mm - 2 * D + Ms) + 0.053 * sind(Mm + 2 * D)
      + 0.046 * sind(2 * D - Ms) + 0.041 * sind(Mm - Ms) - 0.035 * sind(D)
      - 0.031 * sind(Mm + Ms) - 0.015 * sind(2 * F - 2 * D) + 0.011 * sind(Mm - 4 * D);
    lat += -0.173 * sind(F - 2 * D) - 0.055 * sind(Mm - F - 2 * D) - 0.046 * sind(Mm + F - 2 * D)
      + 0.033 * sind(F + 2 * D) + 0.017 * sind(2 * Mm + F);
    const r = p.r - 0.58 * cosd(Mm - 2 * D) - 0.46 * cosd(2 * D); // Earth radii
    return { lon: rev(lon), lat, r };
  }

  function planetPosition(body, d) {
    const el = elements(body, d);
    const h = orbitXYZ(el);
    let hlon = atan2d(h.y, h.x);
    let hlat = atan2d(h.z, Math.sqrt(h.x * h.x + h.y * h.y));
    const Mj = elements('Jupiter', d).M, Ms = elements('Saturn', d).M, Mu = elements('Uranus', d).M;
    if (body === 'Jupiter') {
      hlon += -0.332 * sind(2 * Mj - 5 * Ms - 67.6) - 0.056 * sind(2 * Mj - 2 * Ms + 21) + 0.042 * sind(3 * Mj - 5 * Ms + 21)
        - 0.036 * sind(Mj - 2 * Ms) + 0.022 * cosd(Mj - Ms) + 0.023 * sind(2 * Mj - 3 * Ms + 52) - 0.016 * sind(Mj - 5 * Ms - 69);
    } else if (body === 'Saturn') {
      hlon += 0.812 * sind(2 * Mj - 5 * Ms - 67.6) - 0.229 * cosd(2 * Mj - 4 * Ms - 2) + 0.119 * sind(Mj - 2 * Ms - 3)
        + 0.046 * sind(2 * Mj - 6 * Ms - 69) + 0.014 * sind(Mj - 3 * Ms + 32);
      hlat += -0.02 * cosd(2 * Mj - 4 * Ms - 2) + 0.018 * sind(2 * Mj - 6 * Ms - 49);
    } else if (body === 'Uranus') {
      hlon += 0.04 * sind(Ms - 2 * Mu + 6) + 0.035 * sind(Ms - 3 * Mu + 33) - 0.015 * sind(Mj - Mu + 20);
    }
    const r = h.r;
    const xh = r * cosd(hlon) * cosd(hlat), yh = r * sind(hlon) * cosd(hlat), zh = r * sind(hlat);
    const sun = sunPosition(d);
    const xg = xh + sun.x, yg = yh + sun.y, zg = zh;
    return { lon: rev(atan2d(yg, xg)), lat: atan2d(zg, Math.sqrt(xg * xg + yg * yg)), r: Math.sqrt(xg * xg + yg * yg + zg * zg), helioLon: rev(hlon) };
  }

  function position(body, date) {
    const d = dayNumber(date);
    if (body === 'Sun') return sunPosition(d);
    if (body === 'Moon') return moonPosition(d);
    return planetPosition(body, d);
  }

  // Longitudes of every body, plus daily motion (deg/day, negative = retrograde).
  function chart(date) {
    const out = {};
    const later = new Date(date.getTime() + 3600000);
    for (const b of BODIES) {
      const p = position(b, date);
      const q = position(b, later);
      let speed = (q.lon - p.lon);
      if (speed > 180) speed -= 360;
      if (speed < -180) speed += 360;
      out[b] = { lon: p.lon, lat: p.lat, r: p.r, speed: speed * 24, retrograde: speed < 0, sign: Math.floor(p.lon / 30), degree: p.lon % 30 };
    }
    return out;
  }

  const ASPECTS = [
    { name: 'conjunction', angle: 0, orb: 8, glyph: '☌' },
    { name: 'sextile', angle: 60, orb: 4, glyph: '⚹' },
    { name: 'square', angle: 90, orb: 6, glyph: '□' },
    { name: 'trine', angle: 120, orb: 6, glyph: '△' },
    { name: 'opposition', angle: 180, orb: 8, glyph: '☍' },
  ];

  function separation(a, b) {
    let s = Math.abs(rev(a) - rev(b));
    return s > 180 ? 360 - s : s;
  }

  function aspects(ch) {
    const list = [];
    const names = Object.keys(ch);
    for (let i = 0; i < names.length; i++) {
      for (let j = i + 1; j < names.length; j++) {
        const sep = separation(ch[names[i]].lon, ch[names[j]].lon);
        for (const asp of ASPECTS) {
          const off = Math.abs(sep - asp.angle);
          if (off <= asp.orb) {
            list.push({ a: names[i], b: names[j], type: asp.name, glyph: asp.glyph, orb: off, strength: 1 - off / asp.orb });
          }
        }
      }
    }
    return list;
  }

  // ---- Moon phase ----
  const PHASE_NAMES = ['New Moon', 'Waxing Crescent', 'First Quarter', 'Waxing Gibbous', 'Full Moon', 'Waning Gibbous', 'Last Quarter', 'Waning Crescent'];
  function moonPhase(date) {
    const d = dayNumber(date);
    const elong = rev(moonPosition(d).lon - sunPosition(d).lon);
    const illum = (1 - cosd(elong)) / 2;
    const idx = Math.floor(rev(elong + 22.5) / 45) % 8;
    return { elongation: elong, illumination: illum, name: PHASE_NAMES[idx], index: idx, waxing: elong < 180, age: elong / 360 * 29.530588 };
  }

  // ---- Equatorial / horizontal coordinates ----
  function obliquity(d) { return 23.4393 - 3.563e-7 * d; }
  function eclToEq(lon, lat, d) {
    const ecl = obliquity(d);
    const x = cosd(lon) * cosd(lat);
    const y = sind(lon) * cosd(lat);
    const z = sind(lat);
    const ye = y * cosd(ecl) - z * sind(ecl);
    const ze = y * sind(ecl) + z * cosd(ecl);
    return { ra: rev(atan2d(ye, x)), dec: atan2d(ze, Math.sqrt(x * x + ye * ye)) };
  }
  function gmst(date) {
    const jd = date.getTime() / 86400000 + 2440587.5;
    return rev(280.46061837 + 360.98564736629 * (jd - 2451545));
  }
  // Altitude/azimuth in degrees. Moon gets a topocentric parallax correction on altitude.
  function horizontal(body, date, latDeg, lonDeg) {
    const d = dayNumber(date);
    const p = position(body, date);
    const eq = eclToEq(p.lon, p.lat, d);
    const ha = rev(gmst(date) + lonDeg - eq.ra);
    const sinAlt = sind(latDeg) * sind(eq.dec) + cosd(latDeg) * cosd(eq.dec) * cosd(ha);
    let alt = Math.asin(Math.max(-1, Math.min(1, sinAlt))) * DEG;
    const az = rev(atan2d(sind(ha), cosd(ha) * sind(latDeg) - Math.tan(eq.dec * RAD) * cosd(latDeg)) + 180);
    if (body === 'Moon') alt -= Math.asin(1 / p.r) * DEG * cosd(alt);
    return { alt, az, ra: eq.ra, dec: eq.dec };
  }

  // Find rise/set crossings of altitude `h0` between t0 and t1 by sampling + bisection.
  function crossings(body, t0, t1, lat, lon, h0, stepMin) {
    const out = [];
    const step = (stepMin || 10) * 60000;
    let prevT = t0, prevA = horizontal(body, new Date(t0), lat, lon).alt - h0;
    for (let t = t0 + step; t <= t1 + 1; t += step) {
      const a = horizontal(body, new Date(t), lat, lon).alt - h0;
      if ((prevA < 0) !== (a < 0)) {
        let lo = prevT, hi = t, alo = prevA;
        for (let k = 0; k < 20; k++) {
          const mid = (lo + hi) / 2;
          const am = horizontal(body, new Date(mid), lat, lon).alt - h0;
          if ((alo < 0) === (am < 0)) { lo = mid; alo = am; } else hi = mid;
        }
        out.push({ time: new Date((lo + hi) / 2), type: prevA < 0 ? 'rise' : 'set' });
      }
      prevT = t; prevA = a;
    }
    return out;
  }

  const H0 = { Sun: -0.833, Moon: 0.125 };
  function riseSet(body, date, lat, lon) {
    // Search a window from 36h before to 36h after so callers can pick neighbours.
    return crossings(body, date.getTime() - 36 * 3600000, date.getTime() + 36 * 3600000, lat, lon, H0[body] ?? -0.5667, 10);
  }

  // ---- Planetary hours (Chaldean order) ----
  const CHALDEAN = ['Saturn', 'Jupiter', 'Mars', 'Sun', 'Venus', 'Mercury', 'Moon'];
  const DAY_RULER = ['Sun', 'Moon', 'Mars', 'Mercury', 'Jupiter', 'Venus', 'Saturn']; // by weekday 0=Sun

  function planetaryHour(date, lat, lon) {
    const events = riseSet('Sun', date, lat, lon);
    const t = date.getTime();
    const rises = events.filter((e) => e.type === 'rise').map((e) => e.time.getTime());
    const sets = events.filter((e) => e.type === 'set').map((e) => e.time.getTime());
    if (!rises.length || !sets.length) return null; // polar day/night
    const lastRise = Math.max(...rises.filter((r) => r <= t), -Infinity);
    if (!isFinite(lastRise)) return null;
    const nextRise = Math.min(...rises.filter((r) => r > t), Infinity);
    const setAfter = Math.min(...sets.filter((s) => s > lastRise), Infinity);
    if (!isFinite(nextRise) || !isFinite(setAfter)) return null;
    const isDay = t < setAfter;
    const span = isDay ? (setAfter - lastRise) / 12 : (nextRise - setAfter) / 12;
    const start = isDay ? lastRise : setAfter;
    const n = Math.min(11, Math.floor((t - start) / span));
    const hourNumber = isDay ? n : 12 + n; // 0..23 from sunrise
    // Weekday of the sunrise in local mean solar time at this longitude.
    const localRise = new Date(lastRise + lon / 15 * 3600000);
    const weekday = localRise.getUTCDay();
    const dayRuler = DAY_RULER[weekday];
    const ruler = CHALDEAN[(CHALDEAN.indexOf(dayRuler) + hourNumber) % 7];
    return {
      ruler, dayRuler, hourNumber, isDay,
      start: new Date(start + n * span), end: new Date(start + (n + 1) * span),
      progress: ((t - start) % span) / span,
      sunrise: new Date(lastRise), sunset: new Date(setAfter), nextSunrise: new Date(nextRise),
    };
  }

  // ---- Sun sign from a birthday (month 1-12, day 1-31) ----
  // Uses the Sun's actual longitude at local noon of that day in a reference year,
  // so cusp dates follow the real ingress rather than a fixed table.
  function sunSignFor(month, day, year) {
    const y = year || 2000;
    const date = new Date(Date.UTC(y, month - 1, day, 12));
    return Math.floor(sunPosition(dayNumber(date)).lon / 30);
  }

  function formatLon(lon) {
    const s = Math.floor(lon / 30);
    const deg = lon % 30;
    const dd = Math.floor(deg);
    const mm = Math.floor((deg - dd) * 60);
    return `${dd}°${String(mm).padStart(2, '0')}′ ${SIGNS[s]}`;
  }

  return {
    SIGNS, SIGN_GLYPHS, ELEMENTS, BODIES, GLYPHS, ASPECTS, CHALDEAN,
    dayNumber, position, chart, aspects, separation, moonPhase, horizontal,
    riseSet, planetaryHour, sunSignFor, formatLon, rev,
  };
});
