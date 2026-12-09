#!/usr/bin/env python3
"""Ten immersive Twin Wave stages that go over and around the audience.

Writes them into data/previz_stages.json as the group "Immersive (Dec 9)", replacing any
earlier copy of that group. Run from the twin-wave-previz folder:

    python3 tools/immersive_stages.py

Coordinates: metres, x right, y upstage, z up; the crowd is at negative y (the same as the
rest of previz_stages.json). Rules from Spencer:
  - posts and masts only round the edges of the crowd, never in it
  - something behind the DJ in every design
  - the scrim only above or behind, never in front or in the middle
  - 6 designs for a 60' x 40' crowd, 4 for a 100' x 60' crowd
  - the current kit plus extras, with what to buy listed per design

Every design is checked automatically: nothing stands in the crowd, fabric over the crowd
stays at least 12' up, guy stakes stay out of the crowd, and the parts are counted against
the kit. Loads, sag and wind are NOT engineered here: each design says what to check.
"""

import json
import math
import os
import sys

FT = 0.3048
HERE = os.path.dirname(os.path.abspath(__file__))
STAGES = os.path.join(HERE, '..', 'data', 'previz_stages.json')
GROUP = 'Immersive (Dec 9)'

# The kit (Projects/isv/twin-wave-stage.md, Nov 30 buy list and the lighting inventory).
KIT = {
    'section10': 21, 'section3': 2, 'coupler': 14, 'cheeseborough': 6, 'baseplate': 6, 'guy': 24,
    'sailS': 6, 'sailL': 6, 'scrim': 1, 'hang': 18, 'tiedown': 18,
}
SAIL_DIMS = {  # nominal triangle sizes (base, height) in metres
    'S': (3.42 * FT, 5.67 * FT), 'L': (5.42 * FT, 9.0 * FT),
    'XL': (16 * FT, 13.9 * FT),  # extra: 16' equilateral shade sail
}
RISER = {'cx': 0.0, 'cy': -1.8288, 'w': 2.4384, 'd': 2.4384, 'h': 1.2192}
DJ_Y = -1.8288
RISER_FRONT = RISER['cy'] - RISER['d'] / 2       # -3.05
CLEAR_OVER_CROWD = 12 * FT                       # lowest fabric over the crowd


def r4(v):
    return [round(c, 4) for c in v]


def lerp(a, b, t):
    return [a[i] + (b[i] - a[i]) * t for i in range(3)]


def dist(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def add(a, b):
    return [a[i] + b[i] for i in range(3)]


def sub(a, b):
    return [a[i] - b[i] for i in range(3)]


def scale(a, k):
    return [c * k for c in a]


def norm(a):
    L = math.sqrt(sum(c * c for c in a)) or 1
    return [c / L for c in a]


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


class Stage:
    def __init__(self, key, title, crowd_ft, idea):
        self.key, self.title, self.idea = key, title, idea
        w, d = crowd_ft
        self.crowd = {'w': w * FT, 'd': d * FT}
        # crowd rectangle (stage coords): x in [-w/2, w/2], y from the front edge back
        self.cx0, self.cx1 = -self.crowd['w'] / 2, self.crowd['w'] / 2
        self.cy1 = RISER_FRONT - 1.4                      # front of the crowd
        self.cy0 = self.cy1 - self.crowd['d']             # back of the crowd
        self.posts, self.bars, self.sails, self.ropes, self.membranes = [], [], [], [], []
        self.fixtures, self.tubes, self.stands = [], [], []
        self.scrim = None
        self.projectors, self.proj_targets = [], []
        self.stacks = [[-4.6, -3.9, 0.0], [4.6, -3.9, 0.0]]
        self.cables = []          # (name, length m) steel wire rope, extras
        self.extra = []           # other things to buy, as text
        self.checks = []          # things to check, as text
        self.cue = None

    # ---------- structure ----------
    def in_crowd(self, x, y, margin=0.0):
        return self.cx0 - margin < x < self.cx1 + margin and self.cy0 - margin < y < self.cy1 + margin

    def post(self, pid, x, y, h, out=None, guys=4, guy_at=0.8, spread=0.6):
        """A guyed mast. Guys fan away from `out` (a direction in plan, default away from the crowd centre)."""
        if out is None:
            out = norm([x - 0.0, y - (self.cy0 + self.cy1) / 2, 0])
        a0 = math.atan2(out[1], out[0])
        gz = h * guy_at
        R = max(2.4, h * spread)
        gl = []
        offs = [-55, -18, 18, 55] if guys == 4 else [-40, 0, 40] if guys == 3 else [-30, 30]
        for o in offs:
            a = a0 + math.radians(o)
            gl.append([r4([x, y, gz]), r4([x + R * math.cos(a), y + R * math.sin(a), 0.0])])
        self.posts.append({'id': pid, 'base': r4([x, y, 0.0]), 'top': r4([x, y, h]), 'guys': gl})
        return [x, y, h]

    def bar(self, a, b):
        self.bars.append({'a': r4(a), 'b': r4(b)})

    def cable(self, name, a, b, sag=0.0, n=12):
        """A steel cable from a to b, sagging `sag` metres at mid-span. Returns its points."""
        pts = []
        for i in range(n + 1):
            t = i / n
            p = lerp(a, b, t)
            p[2] -= 4 * sag * t * (1 - t)
            pts.append(p)
        self.ropes.append([r4(p) for p in pts])
        self.cables.append((name, sum(dist(pts[i], pts[i + 1]) for i in range(n))))
        return pts

    @staticmethod
    def on(pts, t):
        """Point at fraction t along a polyline."""
        n = len(pts) - 1
        f = min(max(t, 0), 1) * n
        i = min(int(f), n - 1)
        return lerp(pts[i], pts[i + 1], f - i)

    def sail(self, sid, size, corners, lines):
        """lines: [(corner, kind, to)]; kind 'up' (hang line to structure/cable) or 'down' (tie-down to a stake)."""
        self.sails.append({
            'id': sid, 'size': size, 'corners': [r4(c) for c in corners],
            'point_up': corners[2][2] > (corners[0][2] + corners[1][2]) / 2,
            'lines': [{'corner': c, 'kind': k, 'to': r4(t)} for c, k, t in lines],
        })

    def sail_hang(self, sid, size, top_a, top_b, apex_drop, apex_to=None, twist=0.0):
        """A sail hung by two top corners (on cables/bars), apex pulled down/out to apex_to (an 'up'
        line to other structure) or left free under tension of its own lines. The apex hangs
        apex_drop below the middle of the top edge, offset sideways by `twist` metres in plan."""
        mid = lerp(top_a, top_b, 0.5)
        edge = norm(sub(top_b, top_a))
        side = norm(cross(edge, [0, 0, 1]))
        apex = add(mid, [side[0] * twist, side[1] * twist, -apex_drop])
        lines = [(0, 'up', top_a), (1, 'up', top_b)]
        if apex_to is not None:
            lines.append((2, 'up', apex_to))
        self.sail(sid, size, [top_a, top_b, apex], lines)
        return apex

    def scrim_grid(self, fn, vertical):
        """fn(u, v) -> point, u across 0..1 (13 columns), v 0..1 (11 rows)."""
        self.scrim = {'vertical': vertical, 'grid_u': 13, 'grid_v': 11,
                      'points': [[r4(fn(i / 12, j / 10)) for j in range(11)] for i in range(13)]}

    def membrane(self, mid, fn, kind='solid', area_note=''):
        self.membranes.append({'id': mid, 'kind': kind,
                               'points': [[r4(fn(i / 12, j / 10)) for j in range(11)] for i in range(13)]})
        if area_note:
            self.extra.append(area_note)

    # ---------- lighting (Spencer's owned rig) ----------
    def fx(self, kind, group, pos, aim=None, sail=None, a=None, b=None):
        f = {'kind': kind, 'group': group}
        if pos is not None:
            f['pos'] = r4(pos)
        if aim is not None:
            f['aim'] = r4(aim)
        if sail:
            f['sail'] = sail
        if a is not None:
            f['a'], f['b'] = r4(a), r4(b)
        self.fixtures.append(f)

    def dj_basics(self):
        """Pars on the DJ (key from the front corners, rim from behind) and the riser uplights."""
        h = RISER['h']
        for sx in (-1, 1):
            self.fx('32Par', 'djkey', [sx * 1.6, RISER_FRONT - 0.5, 2.6])
        for sx in (-1, 1):
            self.fx('32Par', 'djrim', [sx * 1.1, RISER['cy'] + RISER['d'] / 2 + 0.4, 2.7])
        for sx in (-1, 1):
            self.fx('9BAT', 'riser', [sx * 0.8, RISER_FRONT - 0.25, 0.05], aim=[sx * 0.6, RISER['cy'], h + 1.6])

    def beams(self, positions):
        """8 moving beams: the two 300Beams first (group A), then six MovingBeams (A, A, B, B, B, B)."""
        kinds = ['300Beam', '300Beam', 'MovingBeam', 'MovingBeam', 'MovingBeam', 'MovingBeam', 'MovingBeam', 'MovingBeam']
        groups = ['A', 'A', 'A', 'A', 'B', 'B', 'B', 'B']
        assert len(positions) == 8
        for k, g, p in zip(kinds, groups, positions):
            self.fx(k, g, p)

    def uplight_sails(self, mounts):
        """12 battery uplights (3BAT), each on a mast clamp or the ground outside the crowd, aimed at a sail."""
        for sid, pos in mounts:
            s = next(x for x in self.sails if x['id'] == sid)
            c = [sum(p[i] for p in s['corners']) / 3 for i in range(3)]
            self.fx('3BAT', sid, pos, aim=c, sail=sid)

    def tube(self, kind, a, b, air=False):
        if air:
            self.tubes.append({'a': r4(a), 'b': r4(b), 'kind': kind})
        else:
            self.fx(kind, 'floorline', None, a=a, b=b)

    # ---------- checks and parts ----------
    def check(self):
        errs = []
        for p in self.posts:
            x, y, _ = p['base']
            if self.in_crowd(x, y, 0.9):
                errs.append(f"post {p['id']} stands in the crowd")
            for _, g in p['guys']:
                if self.in_crowd(g[0], g[1], 0.3):
                    errs.append(f"post {p['id']} guy stake lands in the crowd")
        def over_crowd(pt):
            return self.in_crowd(pt[0], pt[1])
        for s in self.sails:
            for c in s['corners']:
                if over_crowd(c) and c[2] < CLEAR_OVER_CROWD:
                    errs.append(f"sail {s['id']} is {c[2] / FT:.1f}' up over the crowd")
            for l in s['lines']:
                if l['kind'] == 'down' and over_crowd(l['to']):
                    errs.append(f"sail {s['id']} ties down into the crowd")
        for m in self.membranes:
            for row in m['points']:
                for p in row:
                    if over_crowd(p) and p[2] < CLEAR_OVER_CROWD:
                        errs.append(f"canopy {m['id']} is {p[2] / FT:.1f}' up over the crowd")
                        break
        if self.scrim:
            for row in self.scrim['points']:
                for p in row:
                    if over_crowd(p) and p[2] < CLEAR_OVER_CROWD:
                        errs.append('scrim is under 12\' over the crowd')
                        break
            ys = [p[1] for row in self.scrim['points'] for p in row]
            if self.scrim['vertical'] and min(ys) < DJ_Y:
                errs.append('a vertical scrim stands in front of the DJ')
        for f in self.fixtures:
            p = f.get('pos') or lerp(f['a'], f['b'], 0.5)
            if self.in_crowd(p[0], p[1], 0.2) and p[2] < CLEAR_OVER_CROWD:
                errs.append(f"{f['kind']} {f['group']} is in the crowd")
        behind = (self.scrim and max(p[1] for row in self.scrim['points'] for p in row) > DJ_Y) or \
            any(min(c[1] for c in s['corners']) > DJ_Y for s in self.sails) or \
            any(max(p[1] for row in m['points'] for p in row) > DJ_Y + 1 for m in self.membranes) or \
            any(min(t['a'][1], t['b'][1]) > DJ_Y for t in self.tubes)
        if not behind:
            errs.append('nothing behind the DJ')
        dupes = {s['id'] for s in self.sails if sum(1 for t in self.sails if t['id'] == s['id']) > 1}
        if dupes:
            errs.append(f'duplicate sail ids {dupes}')
        return errs

    def parts(self):
        need = {k: 0 for k in KIT}
        notes = []
        for p in self.posts:
            h = p['top'][2]
            n10 = math.ceil(round(h / (10 * FT), 3))
            need['section10'] += n10
            need['coupler'] += max(0, n10 - 1)
            need['baseplate'] += 1
            need['guy'] += len(p['guys'])
        for b in self.bars:
            L = dist(b['a'], b['b'])
            n10 = math.ceil(round(L / (10 * FT), 3))
            need['section10'] += n10
            need['coupler'] += max(0, n10 - 1)
            need['cheeseborough'] += 2
        for s in self.sails:
            key = 'sail' + s['size']
            need[key] = need.get(key, 0) + 1
            for l in s['lines']:
                need['hang' if l['kind'] == 'up' else 'tiedown'] += 1
        if self.scrim:
            need['scrim'] = 1
        own, buy = [], []
        names = {'section10': "10' boom-pole sections", 'section3': "3' sections", 'coupler': 'couplers',
                 'cheeseborough': 'cheeseboroughs', 'baseplate': 'base plates', 'guy': 'guy lines',
                 'sailS': "small spandex triangles (3'-5\" x 5'-8\")", 'sailL': "big spandex triangles (5'-5\" x 9')",
                 'sailXL': 'shade-sail triangles (extra)', 'scrim': "40' x 30' scrim",
                 'hang': 'hang lines', 'tiedown': 'tie-downs'}
        for k, n in need.items():
            if not n:
                continue
            have = KIT.get(k, 0)
            used = min(n, have)
            if used:
                own.append(f'{used} {names[k]}')
            if n > have:
                buy.append(f'{n - have} {names[k]}')
        xl = [s for s in self.sails if s['size'] == 'XL']
        if xl:
            edges = sorted(max(dist(s['corners'][i], s['corners'][(i + 1) % 3]) for i in range(3)) for s in xl)
            buy = [t for t in buy if 'shade-sail' not in t]
            buy.append(f"{len(xl)} custom shade-sail triangles, longest edge {edges[0] / FT:.0f}′ to {edges[-1] / FT:.0f}′ "
                       "(cut to the corner points in the stage file)")
        if self.cables:
            total = sum(L for _, L in self.cables) / FT
            buy.append(f"{len(self.cables)} steel wire-rope cables, {total:.0f}' in all (with thimbles, shackles and turnbuckles)")
        buy += self.extra
        return {'own': own, 'buy': buy, 'checks': self.checks}

    def to_json(self):
        lines = sum(1 for p in self.posts) and None
        return {
            'key': self.key, 'title': self.title, 'group': GROUP, 'idea': self.idea,
            'posts': self.posts, 'bars': self.bars, 'scrim': self.scrim, 'sails': self.sails,
            'stands': self.stands, 'tubes': self.tubes, 'fabrics': [], 'ropes': self.ropes,
            'membranes': self.membranes, 'crowd': {k: round(v, 4) for k, v in self.crowd.items()},
            'fixtures': self.fixtures, 'projectors': [r4(p) for p in self.projectors],
            'riser': RISER, 'dj_y': DJ_Y, 'stacks': self.stacks,
            'cue': {'name': self.title.split(' · ')[-1], 'note': '', 'proj': {'targets': self.proj_targets}},
            'parts': self.parts(),
        }


MED = (60, 40)
BIG = (100, 60)
STD_CHECKS = [
    'Mast, cable and anchor loads, cable sag and wind need a rigger or engineer: none of this is calculated.',
    'Fabric over a crowd must be flame-retardant (certificate) and every overhead item needs a safety.',
]


def scrim_backdrop(st, y, bottom=0.6, width=40 * FT, height=30 * FT, bow=0.0, x0=0.0):
    """The 40' x 30' scrim as a vertical backdrop behind the DJ at depth y, hung from a 40' bar
    on two 30' masts (the masts are the kit's posts)."""
    top = bottom + height
    st.post('SL', x0 - width / 2 - 0.3, y, top + 0.3, out=[-0.5, 1, 0])
    st.post('SR', x0 + width / 2 + 0.3, y, top + 0.3, out=[0.5, 1, 0])
    st.bar([x0 - width / 2 - 0.3, y, top], [x0 + width / 2 + 0.3, y, top])
    st.scrim_grid(lambda u, v: [x0 - width / 2 + u * width, y + bow * math.sin(math.pi * u), bottom + v * height], True)


# =====================================================================================
# 60' x 40' crowd
# =====================================================================================

def ribcage():
    st = Stage('im01_ribcage', 'I1 · Ribcage', MED,
               "Six steel ribs cross over the crowd from 28′ masts along both sides, each sagging to about 23′ in the middle. "
               "Under every rib hang two spandex triangles, apex down, tied forward to the next rib, so walking in you pass under a "
               "spine of white fins that shrink toward the back (big ones near the DJ, small ones at the back). Behind the DJ the scrim "
               "stands as a 40′ × 30′ backdrop for rear projection, and the eight beams stand in a line at the foot of the scrim.")
    H = 28 * FT
    xs = st.cx1 + 1.3
    ys = [st.cy1 + 0.2 - k * (st.crowd['d'] + 0.2) / 5 for k in range(6)]
    ribs = []
    for k, y in enumerate(ys):
        a = st.post(f'R{k + 1}L', -xs, y, H, out=[-1, 0, 0], guys=3)
        b = st.post(f'R{k + 1}R', xs, y, H, out=[1, 0, 0], guys=3)
        ribs.append(st.cable(f'rib {k + 1}', a, b, sag=1.5))
    for k in range(6):
        size = 'L' if k < 3 else 'S'
        base, height = SAIL_DIMS[size]
        nxt = ribs[min(k + 1, 5)] if k < 5 else ribs[k - 1]
        for side, t in (('a', 0.3), ('b', 0.7)):
            ta, tb = st.on(ribs[k], t - base / 2 / 21.0), st.on(ribs[k], t + base / 2 / 21.0)
            sid = f'{"L" if size == "L" else "S"}{k + 1 if size == "L" else k - 2}{side}'
            st.sail_hang(sid, size, ta, tb, height * 0.95, apex_to=st.on(nxt, t), twist=-0.6)
    scrim_backdrop(st, y=3.6)
    st.dj_basics()
    st.beams([[x, 2.9, 0.3] for x in (-5.2, -3.7, -2.2, -0.75, 0.75, 2.2, 3.7, 5.2)])
    # floods: four wash the ribs from the side masts' feet, two backlight the scrim
    for sx in (-1, 1):
        for y in (ys[1], ys[4]):
            st.fx('440Flood', 'wash', [sx * (xs - 0.6), y, 0.1], aim=[0, y, 5.8])
    for sx in (-1, 1):
        st.fx('440Flood', 'back', [sx * 3.0, 6.2, 0.05], aim=[sx * 1.5, 3.6, 5.0])
    mounts = []
    for s in st.sails:
        c = s['corners'][2]
        mx = xs if c[0] > 0 else -xs
        mounts.append((s['id'], [mx, c[1], 3.2]))
    st.uplight_sails(mounts)
    # tubes: the 8′ tubes stand up the scrim masts; the 4′ tubes run along the stage edge
    for sx in (-1, 1):
        x = sx * (20 * FT + 0.3)
        st.tube('8Tube', [x - sx * 0.35, 3.3, 0.1], [x - sx * 0.35, 3.3, 2.5])
        st.tube('8Tube', [x - sx * 0.35, 3.3, 2.6], [x - sx * 0.35, 3.3, 5.0])
    for k in range(7):
        x = -3.6 + k * 1.2
        st.tube('4Tube', [x - 0.55, RISER_FRONT - 0.15, 0.05], [x + 0.55, RISER_FRONT - 0.15, 0.05])
    st.projectors = [[0, 9.5, 2.2], [-6.5, -2.4, 0.4], [6.5, -2.4, 0.4]]
    st.proj_targets = [{'scrim': True, 'span': [0, 1]}, {'sails': 'left'}, {'sails': 'right'}]
    st.checks += ["P1 rear-projects onto the scrim from 20′ behind it (y = 31′).",
                  'The apex lines run forward to the next rib, so every rib cable takes a sideways pull.'] + STD_CHECKS
    return st


def twisted_sky():
    st = Stage('im02_twisted_sky', 'I2 · Twisted sky', MED,
               "One white stretch canopy twisted into a saddle (a hyperbolic paraboloid) over the whole crowd: high at the front-left "
               "and back-right corners (30′), low at the other two (16′), so the roof seems to spin as you walk under it. Behind the "
               "DJ the twelve spandex triangles fan out like a peacock's tail from a point above the DJ's head, on a 40′ bar.")
    lo, hi = 16 * FT, 30 * FT
    x0, x1 = st.cx0 - 1.3, st.cx1 + 1.3
    y0, y1 = st.cy0 - 1.0, st.cy1 + 0.3
    A = st.post('CFL', x0, y1, hi + 0.3, out=[-1, 0.4, 0])
    B = st.post('CFR', x1, y1, lo + 0.3, out=[1, 0.4, 0])
    C = st.post('CBL', x0, y0, lo + 0.3, out=[-1, -1, 0])
    D = st.post('CBR', x1, y0, hi + 0.3, out=[1, -1, 0])

    def hypar(u, v):
        # u across (left->right), v front->back
        top = lerp([x0, y1, hi], [x1, y1, lo], u)
        bot = lerp([x0, y0, lo], [x1, y0, hi], u)
        p = lerp(top, bot, v)
        p[2] -= 0.35 * math.sin(math.pi * u) * math.sin(math.pi * v)  # a little belly
        return p
    st.membrane('Twisted canopy', hypar, 'solid',
                "1 white flame-retardant stretch canopy, about 63′ × 44′, with corner plates and edge cables")
    for p, q in ((A, B), (B, D), (D, C), (C, A)):
        st.cables.append(('canopy edge cable', dist(p, q)))
    # peacock fan behind the DJ
    st.post('FL', -6.4, 2.6, 22 * FT, out=[-0.4, 1, 0])
    st.post('FR', 6.4, 2.6, 22 * FT, out=[0.4, 1, 0])
    bar_z = 22 * FT - 0.2
    st.bar([-6.4, 2.6, bar_z], [6.4, 2.6, bar_z])
    hub = [0, 1.9, 3.4]
    sizes = ['S', 'L'] * 6
    for k in range(12):
        ang = math.radians(-78 + k * (156 / 11))
        size = sizes[k]
        base, height = SAIL_DIMS[size]
        L = height * (1.15 if size == 'L' else 1.6)
        tip = [hub[0] + math.sin(ang) * L * 2.2, hub[1] + 0.25 * (k % 2), hub[2] + math.cos(ang) * L * 1.5]
        dirv = norm(sub(tip, hub))
        perp = norm(cross(dirv, [0, 1, 0]))
        root = add(hub, scale(dirv, 0.7))
        a = add(tip, scale(perp, base / 2))
        b = add(tip, scale(perp, -base / 2))
        sid = f'{size}{k // 2 + 1}{"a" if k % 2 == 0 else "b"}'
        bar_pt = [max(-6.3, min(6.3, tip[0])), 2.6, bar_z]
        st.sail(sid, size, [a, b, root], [(0, 'up', bar_pt), (1, 'up', bar_pt), (2, 'down', [root[0] * 0.5, 1.6, 0])])
    st.dj_basics()
    st.beams([[-9.6, -3.4, 0.3], [9.6, -3.4, 0.3], [-9.9, -8.0, 0.3], [9.9, -8.0, 0.3],
              [-9.9, -12.5, 0.3], [9.9, -12.5, 0.3], [-4.0, 1.0, 0.3], [4.0, 1.0, 0.3]])
    for (x, y) in ((x0 + 0.5, y1 + 0.3), (x1 - 0.5, y1 + 0.3), (x0 + 0.5, y0 - 0.3), (x1 - 0.5, y0 - 0.3)):
        st.fx('440Flood', 'wash', [x, y, 0.1], aim=[0, (y0 + y1) / 2, 6.5])
    for sx in (-1, 1):
        st.fx('440Flood', 'back', [sx * 2.4, 5.4, 0.05], aim=[sx * 3.0, 2.2, 4.5])
    st.uplight_sails([(s['id'], [s['corners'][2][0] * 0.6, 3.6, 0.05]) for s in st.sails])
    for k, x in enumerate((-6.4, -6.4, 6.4, 6.4)):
        z0 = 0.15 + (k % 2) * 2.5
        st.tube('8Tube', [x + (0.3 if x < 0 else -0.3), 2.6, z0], [x + (0.3 if x < 0 else -0.3), 2.6, z0 + 2.4])
    for k in range(7):
        a = math.radians(-60 + k * 20)
        st.tube('4Tube', [math.sin(a) * 2.2, 1.0 + math.cos(a) * 0.3, 0.05], [math.sin(a) * 3.3, 1.0 + math.cos(a) * 0.9, 0.05])
    st.projectors = [[0, st.cy0 - 2.5, 3.2], [-3.2, RISER_FRONT + 0.3, 0.35], [3.2, RISER_FRONT + 0.3, 0.35]]
    st.proj_targets = [{'membranes': True}, {'sails': 'left'}, {'sails': 'right'}]
    st.checks += ['P1 throws up from the back of the crowd onto the underside of the canopy: low corners may clip the picture.',
                  'A hypar canopy pulls hard on its corners: the corner masts need big ground anchors.'] + STD_CHECKS
    st.extra.append('scrim not used in this design')
    return st


def halo():
    st = Stage('im03_halo', 'I3 · Halo', MED,
               "Six masts stand in a ring round the crowd, joined at 30′ by a ring cable. Twelve big custom shade sails lean in from the ring "
               "toward a small steel ring floating 24′ over the middle, like the petals of a crown with an open sky in the centre. "
               "Behind the DJ the scrim hangs as a curved backdrop, and the twelve kit triangles line its foot as a low wave.")
    cx, cy = 0.0, (st.cy0 + st.cy1) / 2
    R = 13.2
    H = 30 * FT
    ring = []
    for k in range(6):
        a = math.radians(90 + 30 + k * 60)
        x, y = cx + R * math.cos(a) * 0.95, cy + R * math.sin(a) * 0.82
        ring.append(st.post(f'H{k + 1}', x, y, H + 0.3, out=[math.cos(a), math.sin(a), 0], guys=3))
    tops = [[p[0], p[1], H] for p in ring]
    for k in range(6):
        st.cable(f'ring {k + 1}', tops[k], tops[(k + 1) % 6], sag=0.25, n=6)
    ocz = 24 * FT
    oc = [[cx + 1.5 * math.cos(math.radians(k * 30)), cy + 1.5 * math.sin(math.radians(k * 30)), ocz] for k in range(12)]
    for k in range(12):
        st.ropes.append([r4(oc[k]), r4(oc[(k + 1) % 12])])
    st.extra.append("1 steel oculus ring, 10′ across, with 6 spokes to the masts")
    for k in range(6):
        st.cable(f'spoke {k + 1}', tops[k], [cx + 1.5 * math.cos(math.atan2(tops[k][1] - cy, tops[k][0] - cx)),
                                             cy + 1.5 * math.sin(math.atan2(tops[k][1] - cy, tops[k][0] - cx)), ocz], sag=0.1, n=4)
    for k in range(12):
        i = k // 2
        seg = (tops[i], tops[(i + 1) % 6])
        t0, t1 = (0.05, 0.5) if k % 2 == 0 else (0.5, 0.95)
        a, b = lerp(seg[0], seg[1], t0), lerp(seg[0], seg[1], t1)
        a[2] -= 0.3
        b[2] -= 0.3
        mid = lerp(a, b, 0.5)
        ang = math.atan2(mid[1] - cy, mid[0] - cx)
        apex = [cx + 2.0 * math.cos(ang), cy + 2.0 * math.sin(ang), ocz - 0.8]
        st.sail(f'X{k + 1}', 'XL', [a, b, apex], [(0, 'up', a), (1, 'up', b), (2, 'up', [cx + 1.5 * math.cos(ang), cy + 1.5 * math.sin(ang), ocz])])
    # backdrop: the scrim bowed back behind the DJ, on two kit posts
    scrim_backdrop(st, y=3.2, bow=1.6, bottom=1.0)
    for k in range(12):
        size = 'L' if k % 2 == 0 else 'S'
        base, height = SAIL_DIMS[size]
        x = -5.5 + k * 1.0
        up = k % 2 == 0
        y = 2.4
        if up:
            st.sail(f'W{k + 1}', size, [[x - base / 2, y, 0.25], [x + base / 2, y, 0.25], [x, y, 0.25 + height * 0.5]],
                    [(0, 'down', [x - base / 2, y, 0]), (1, 'down', [x + base / 2, y, 0]), (2, 'up', [x, 3.2, 10.3])])
        else:
            st.sail(f'W{k + 1}', size, [[x - base / 2, y + 0.4, 1.9], [x + base / 2, y + 0.4, 1.9], [x, y + 0.4, 1.9 - height * 0.45]],
                    [(0, 'up', [x - base / 2, 3.2, 10.3]), (1, 'up', [x + base / 2, 3.2, 10.3]), (2, 'down', [x, y + 0.4, 0])])
    st.dj_basics()
    st.beams([[t[0] * 0.92, t[1] * 0.98 + (0 if t[1] < cy else 0), 0.3] for t in ring] + [[-3.0, 1.2, 0.3], [3.0, 1.2, 0.3]])
    # 12 uplights on the six masts, two each, aimed at the crown sails
    mounts = []
    for k in range(12):
        m = ring[k // 2]
        mounts.append((f'X{k + 1}', [m[0], m[1], 3.0 + 0.4 * (k % 2)]))
    st.uplight_sails(mounts)
    for t in ring[:4]:
        st.fx('440Flood', 'wash', [t[0] * 0.9, t[1] + (1 if t[1] < cy else -1) * 0.0, 0.1], aim=[cx, cy, ocz])
    for sx in (-1, 1):
        st.fx('440Flood', 'back', [sx * 2.5, 6.0, 0.05], aim=[sx * 2.0, 3.6, 5.5])
    for k in range(4):
        x = -4.5 + k * 3.0
        st.tube('8Tube', [x - 1.2, 1.9, 0.05], [x + 1.2, 1.9, 0.05])
    for k in range(7):
        a = math.radians(200 + k * 20)
        st.tube('4Tube', [cx + 2.6 * math.cos(a), RISER_FRONT - 0.4 + 0.2 * math.sin(a), 0.05], [cx + 2.6 * math.cos(a) + 0.9, RISER_FRONT - 0.4, 0.05]) if False else \
            st.tube('4Tube', [-3.9 + k * 1.3 - 0.55, RISER_FRONT - 0.2, 0.05], [-3.9 + k * 1.3 + 0.55, RISER_FRONT - 0.2, 0.05])
    st.projectors = [[0, 9.0, 3.0], [-4.0, st.cy0 - 2.0, 3.0], [4.0, st.cy0 - 2.0, 3.0]]
    st.proj_targets = [{'scrim': True, 'span': [0, 1]}, {'sails': 'left'}, {'sails': 'right'}]
    st.checks += ['The ring cable and oculus pull every mast inward: each mast needs a heavy back guy.',
                  'P2 and P3 throw up from behind the crowd onto the undersides of the crown sails.'] + STD_CHECKS
    return st


def vortex():
    st = Stage('im04_vortex', 'I4 · Vortex', MED,
               "A 32′ mast rises behind the DJ. Twelve cables spin out from its top to masts round the crowd like the spokes of a "
               "turning wheel, and the twelve spandex triangles ride the spokes in a spiral: the first one close behind the DJ's head, "
               "each next one further out, higher and turned a little more, so the whole roof seems to swirl out of the booth. "
               "The 8′ tubes ring the central mast as a column of light.")
    hub = st.post('HUB', 0.0, 2.6, 32 * FT + 0.3, out=[0, 1, 0])
    hubtop = [0, 2.6, 32 * FT]
    outer = []
    n = 8
    for k in range(n):
        a = math.radians(-180 + 15 + k * (150 / (n - 1)))
        x = (st.cx1 + 1.4) * math.cos(a) * 1.05
        y = st.cy0 - 0.0 + (st.cy1 - st.cy0) * 0 + (math.sin(a) * (st.crowd['d'] + 2.0)) + st.cy1 + 0.6
        if y > st.cy1 + 0.5 and abs(x) < st.cx1 + 1.0:
            x = math.copysign(st.cx1 + 1.4, x)
        outer.append(st.post(f'V{k + 1}', x, y, 22 * FT + 0.3, guys=3))
    spokes = [st.cable(f'spoke {k + 1}', hubtop, [o[0], o[1], 22 * FT], sag=0.6, n=12) for k, o in enumerate(outer)]
    sizes = ['S'] * 6 + ['L'] * 6
    for k in range(12):
        sp = spokes[k % n]
        t = 0.18 + 0.065 * k
        size = sizes[k]
        base, height = SAIL_DIMS[size]
        a = st.on(sp, t - base / 2 / 26)
        b = st.on(sp, t + base / 2 / 26)
        nxt = spokes[(k + 1) % n]
        apex_to = st.on(nxt, t + 0.05)
        sid = f'{size}{(k % 6) + 1}{"a" if k < 6 else "b"}' if size == 'S' else f'L{k - 5}'
        st.sail_hang(sid, size, a, b, height * 0.6, apex_to=apex_to, twist=1.0)
    for k in range(4):
        ang = math.radians(45 + k * 90)
        x, y = 0.45 * math.cos(ang), 2.6 + 0.45 * math.sin(ang)
        st.tube('8Tube', [x, y, 2.6], [x, y, 5.0], air=True)
    # behind the DJ, under the hub: the scrim bowed round the mast as a half-cylinder
    st.post('SL', -6.4, 3.4, 9.4, out=[-1, 0.5, 0], guys=3)
    st.post('SR', 6.4, 3.4, 9.4, out=[1, 0.5, 0], guys=3)
    st.bar([-6.4, 3.4, 9.2], [6.4, 3.4, 9.2])
    st.scrim_grid(lambda u, v: [-6.1 + 12.2 * u, 3.4 + 1.8 * math.sin(math.pi * u), 0.4 + v * 8.6], True)
    st.dj_basics()
    st.beams([[o[0] * 0.94, o[1] + (0.6 if o[1] < st.cy1 else -0.0), 0.3] for o in outer])
    mounts = [(s['id'], [outer[k % n][0] * 0.98, outer[k % n][1], 3.0]) for k, s in enumerate(st.sails)]
    st.uplight_sails(mounts)
    for o in outer[1::2]:
        st.fx('440Flood', 'wash', [o[0] * 0.9, o[1], 0.1], aim=[0, -5, 7.5])
    for sx in (-1, 1):
        st.fx('440Flood', 'back', [sx * 2.2, 6.4, 0.05], aim=[sx * 2.5, 3.8, 5.0])
    for k in range(7):
        a = math.radians(-150 + k * 50)
        st.tube('4Tube', [1.6 * math.cos(a), 2.6 + 1.6 * math.sin(a) * 0.5 + 1.0, 0.05],
                [2.6 * math.cos(a), 2.6 + 2.6 * math.sin(a) * 0.5 + 1.0, 0.05]) if False else \
            st.tube('4Tube', [-3.6 + k * 1.2, RISER_FRONT - 0.2, 0.05], [-3.6 + k * 1.2, RISER_FRONT - 0.2, 1.25])
    st.projectors = [[0, 9.5, 2.5], [-9.8, -2.2, 0.4], [9.8, -2.2, 0.4]]
    st.proj_targets = [{'scrim': True, 'span': [0, 1]}, {'sails': 'left'}, {'sails': 'right'}]
    st.checks += ['The hub mast carries eight spokes: it needs a heavy back-guy fan and probably a bigger section than boom pole.'] + STD_CHECKS
    return st


def cloud_ceiling():
    st = Stage('im05_cloud', 'I5 · Cloud ceiling', MED,
               "A loose ceiling of 24 triangles floats over the crowd between 16′ and 26′, each at its own tilt and turn, hung "
               "from a grid of five cables strung between masts along both sides: from inside it reads like low cloud breaking up. "
               "Behind the DJ the scrim is the backdrop and the eleven tubes stand in front of it as a wall of light.")
    xs = st.cx1 + 1.3
    ys = [st.cy1 + 0.6 - k * (st.crowd['d'] + 1.2) / 4 for k in range(5)]
    cables = []
    for k, y in enumerate(ys):
        h = (27 - k * 0.8) * FT
        a = st.post(f'C{k + 1}L', -xs, y, h, out=[-1, 0, 0], guys=3)
        b = st.post(f'C{k + 1}R', xs, y, h, out=[1, 0, 0], guys=3)
        cables.append(st.cable(f'cross {k + 1}', a, b, sag=1.0))
    import random
    rng = random.Random(5)
    k = 0
    sizes = ['S'] * 6 + ['L'] * 6 + ['S'] * 6 + ['L'] * 6
    for row in range(4):
        for col in range(6):
            size = sizes[k]
            base, height = SAIL_DIMS[size]
            t = (col + 0.5) / 6 + rng.uniform(-0.03, 0.03)
            front, back = cables[row], cables[row + 1]
            p0, p1 = st.on(front, t - 0.04), st.on(front, t + 0.04)
            q = st.on(back, t + rng.uniform(-0.04, 0.04))
            zdrop = rng.uniform(0.6, 2.4)
            a = [p0[0], p0[1] - 0.5, p0[2] - zdrop]
            b = [p1[0], p1[1] - 0.5, p1[2] - zdrop + rng.uniform(-0.6, 0.6)]
            apex = lerp(lerp(a, b, 0.5), [q[0], q[1] + 0.6, q[2] - rng.uniform(0.3, 2.0)], min(1.0, height / dist(lerp(a, b, 0.5), q)))
            sid = f'{size}{row + 1}{"abcdef"[col]}'
            st.sail(sid, size, [a, b, apex], [(0, 'up', p0), (1, 'up', p1), (2, 'up', q)])
            k += 1
    scrim_backdrop(st, y=4.2)
    # light wall: 4 x 8′ and 7 x 4′ tubes standing in a row 4′ in front of the scrim
    xsw = [-5.6, -4.0, -2.4, -1.2, -0.4, 0.4, 1.2, 2.4, 4.0, 5.6, 0.0]
    for i, x in enumerate([-5.6, -2.0, 2.0, 5.6]):
        st.tube('8Tube', [x, 3.0, 0.1], [x, 3.0, 2.5], air=True)
    for x in [-4.6, -3.4, -0.9, 0.0, 0.9, 3.4, 4.6]:
        st.tube('4Tube', [x, 3.0, 0.1], [x, 3.0, 1.3], air=True)
    st.dj_basics()
    st.beams([[-xs + 0.6, y, 0.3] for y in ys[:4]] + [[xs - 0.6, y, 0.3] for y in ys[:4]])
    st.uplight_sails([(s['id'], [math.copysign(xs, s['corners'][2][0]), s['corners'][2][1], 3.0]) for s in st.sails[:12]])
    for sx in (-1, 1):
        for y in (ys[1], ys[3]):
            st.fx('440Flood', 'wash', [sx * (xs - 0.5), y, 0.1], aim=[-sx * 2.0, y, 6.5])
    for sx in (-1, 1):
        st.fx('440Flood', 'back', [sx * 2.8, 7.0, 0.05], aim=[sx * 1.5, 4.2, 5.0])
    st.projectors = [[0, 10.0, 2.5], [-xs + 0.8, st.cy0 - 1.5, 2.6], [xs - 0.8, st.cy0 - 1.5, 2.6]]
    st.proj_targets = [{'scrim': True, 'span': [0, 1]}, {'sails': 'left'}, {'sails': 'right'}]
    st.extra.append("12 more spandex triangles (6 small, 6 big) for the second half of the cloud")
    st.checks += ['Only 12 of the 24 sails get an uplight (the kit has 12 3BATs); the rest are lit by the floods and projection.',
                  'Tubes standing on end need bases or a frame: not designed here.'] + STD_CHECKS
    return st


def wave():
    st = Stage('im06_wave', 'I6 · Breaking wave', MED,
               "The scrim becomes a breaking wave: it rises straight up behind the DJ, curls forward over the booth and breaks over "
               "the front third of the crowd at 18′. Projected from behind and below, the video rolls up the face and over your head. "
               "The twelve triangles stand along both sides of the crowd as tall fins, turned toward the DJ, like spray off the wave.")
    # wave frame: two 32′ masts behind, two 20′ masts in front at the crowd's sides, a 40′ bar on each pair
    st.post('WL', -6.6, 3.8, 32 * FT, out=[-0.5, 1, 0])
    st.post('WR', 6.6, 3.8, 32 * FT, out=[0.5, 1, 0])
    st.bar([-6.6, 3.8, 32 * FT - 0.3], [6.6, 3.8, 32 * FT - 0.3])
    fy = st.cy1 - 0.4 - 3.2
    st.post('FL', -(st.cx1 + 1.2), fy, 20 * FT, out=[-1, 0, 0], guys=3)
    st.post('FR', st.cx1 + 1.2, fy, 20 * FT, out=[1, 0, 0], guys=3)
    st.cable('wave lip', [-(st.cx1 + 1.2), fy, 20 * FT - 0.3], [st.cx1 + 1.2, fy, 20 * FT - 0.3], sag=0.6)
    top = 32 * FT - 0.3

    def curl(u, v):
        # v: 0 at the bottom behind the DJ, up the face, over the top, down to the lip
        x = -6.1 + 12.2 * u
        if v < 0.55:
            w = v / 0.55
            return [x, 3.8 - 0.5 * w * w, 0.4 + w * (top - 0.4)]
        w = (v - 0.55) / 0.45
        y = 3.8 - 0.5 - w * (3.8 - 0.5 - fy)
        z = top - (top - (20 * FT - 0.9)) * w * w
        xx = x * (1 + w * 0.45)
        return [xx, y, z - 0.25 * math.sin(math.pi * u)]
    st.scrim_grid(curl, False)
    st.extra.append('the scrim is cut and re-hemmed into a curl (or a second, 40′ × 50′ scrim): the 40′ × 30′ is too short for this path')
    # fins along the sides
    for k in range(12):
        side = -1 if k < 6 else 1
        j = k % 6
        size = 'L' if j < 3 else 'S'
        base, height = SAIL_DIMS[size]
        y = st.cy1 - 0.8 - j * 2.1
        x = side * (st.cx1 + 0.9)
        turn = math.radians(30) * side
        dx, dy = math.cos(turn) * base / 2, math.sin(turn) * base / 2
        a = [x - dx, y - dy, 0.4]
        b = [x + dx, y + dy, 0.4]
        apex = [x, y, 0.4 + height * 1.0]
        mast = st.post(f'F{k + 1}', x + side * 0.8, y, 12 * FT, out=[side, 0, 0], guys=2)
        st.sail(f'{size}{j + 1 if size == "L" else j - 2}{"a" if side < 0 else "b"}', size, [a, b, apex],
                [(0, 'down', [a[0], a[1], 0]), (1, 'down', [b[0], b[1], 0]), (2, 'up', [mast[0], mast[1], mast[2] - 0.2])])
    st.dj_basics()
    st.beams([[x, 2.8, 0.3] for x in (-5.4, -3.8, -2.2, -0.8, 0.8, 2.2, 3.8, 5.4)])
    st.uplight_sails([(s['id'], [math.copysign(st.cx1 + 1.6, s['corners'][2][0]), s['corners'][2][1] + 0.9, 0.05]) for s in st.sails])
    for sx in (-1, 1):
        st.fx('440Flood', 'wash', [sx * 6.0, 5.6, 0.1], aim=[sx * 3.0, 3.0, 8.0])
        st.fx('440Flood', 'wash', [sx * (st.cx1 + 1.0), fy - 1.0, 0.1], aim=[sx * 2.0, fy + 2.0, 6.0])
    for sx in (-1, 1):
        st.fx('440Flood', 'back', [sx * 2.0, 6.5, 0.05], aim=[sx * 1.0, 3.8, 6.0])
    for k in range(4):
        x = -4.2 + k * 2.8
        st.tube('8Tube', [x - 1.2, RISER_FRONT - 0.2, 0.05], [x + 1.2, RISER_FRONT - 0.2, 0.05])
    for k in range(7):
        st.tube('4Tube', [-(st.cx1 + 0.2), st.cy1 - 1.0 - k * 1.7, 0.05], [-(st.cx1 + 0.2), st.cy1 - 2.1 - k * 1.7, 0.05]) if k < 4 else \
            st.tube('4Tube', [st.cx1 + 0.2, st.cy1 - 1.0 - (k - 4) * 1.7, 0.05], [st.cx1 + 0.2, st.cy1 - 2.1 - (k - 4) * 1.7, 0.05])
    st.projectors = [[0, 11.0, 1.0], [-3.0, 1.2, 0.3], [3.0, 1.2, 0.3]]
    st.proj_targets = [{'scrim': True, 'span': [0, 1]}, {'scrim': True, 'span': [0, 0.55]}, {'scrim': True, 'span': [0.45, 1]}]
    st.checks += ['The curl needs battens or a cable net inside the scrim to hold its shape; the lip cable takes the pull.',
                  'Spencer\'s rule: the scrim is only above and behind here (it never comes down in front of the crowd).'] + STD_CHECKS
    return st


# =====================================================================================
# 100' x 60' crowd
# =====================================================================================

def nave():
    st = Stage('im07_nave', 'I7 · Cathedral nave', BIG,
               "A 100′-long nave: five pairs of 30′ masts down both sides carry pointed arches of cable that meet a ridge cable 40′ up "
               "the middle. Gauze panels hang in alternate bays like a vaulted ceiling you can see the sky through. At the altar end "
               "the scrim stands 40′ wide behind the DJ, and the twelve triangles rise up its sides as tall stained-glass lancets.")
    xs = st.cx1 + 1.6
    n = 5
    ys = [st.cy1 + 0.2 - k * (st.crowd['d'] + 0.4) / (n - 1) for k in range(n)]
    ridge_front = st.post('RF', 0.0, 2.4, 42 * FT, out=[0, 1, 0])
    ridge_back = st.post('RB', 0.0, st.cy0 - 3.0, 42 * FT, out=[0, -1, 0])
    ridge = st.cable('ridge', [0, 2.4, 40 * FT], [0, st.cy0 - 3.0, 40 * FT], sag=1.4, n=20)
    arches = []
    for k, y in enumerate(ys):
        a = st.post(f'N{k + 1}L', -xs, y, 30 * FT, out=[-1, 0, 0], guys=3)
        b = st.post(f'N{k + 1}R', xs, y, 30 * FT, out=[1, 0, 0], guys=3)
        t = (2.4 - y) / (2.4 - (st.cy0 - 3.0))
        apex = st.on(ridge, t)
        l = st.cable(f'arch {k + 1}L', [-xs, y, 30 * FT - 0.2], apex, sag=0.9, n=10)
        r = st.cable(f'arch {k + 1}R', [xs, y, 30 * FT - 0.2], apex, sag=0.9, n=10)
        arches.append((l, r))
    for k in range(0, n - 1, 2):
        (l0, r0), (l1, r1) = arches[k], arches[k + 1]
        for side, (A, B) in (('L', (l0, l1)), ('R', (r0, r1))):
            st.membrane(f'Vault {k // 2 + 1}{side}', lambda u, v, A=A, B=B: (lambda p: [p[0], p[1], p[2] - 0.6 * math.sin(math.pi * u) * math.sin(math.pi * v)])(lerp(st.on(A, v), st.on(B, v), u)), 'gauze')
    st.extra.append("4 gauze vault panels, about 22′ × 40′ each (sharkstooth or hologauze, flame-retardant)")
    scrim_backdrop(st, y=3.4, bottom=0.8)
    for k in range(12):
        side = -1 if k < 6 else 1
        j = k % 6
        size = 'L' if j % 2 == 0 else 'S'
        base, height = SAIL_DIMS[size]
        x = side * (6.8 + 0.2 * j)
        z0 = 0.5 + j * 1.5
        st.sail(f'{size}{j // 2 + 1}{"ab"[side > 0]}' if size == 'L' else f'S{j // 2 + 1}{"ab"[side > 0]}', size,
                [[x - base / 2, 3.2, z0], [x + base / 2, 3.2, z0], [x, 3.2, z0 + height]],
                [(0, 'up', [side * 6.4, 3.4, z0]), (1, 'up', [side * 6.4, 3.4, z0]), (2, 'up', [side * 6.4, 3.4, z0 + height])])
    st.dj_basics()
    st.beams([[-xs + 0.7, ys[0], 0.3], [xs - 0.7, ys[0], 0.3], [-xs + 0.7, ys[1], 0.3], [xs - 0.7, ys[1], 0.3],
              [-xs + 0.7, ys[2], 0.3], [xs - 0.7, ys[2], 0.3], [-xs + 0.7, ys[3], 0.3], [xs - 0.7, ys[3], 0.3]])
    st.uplight_sails([(s['id'], [s['corners'][2][0] * 0.92, 2.4, 0.05]) for s in st.sails])
    for sx in (-1, 1):
        for y in (ys[1], ys[3]):
            st.fx('440Flood', 'wash', [sx * (xs - 0.5), y, 0.1], aim=[-sx * 3.0, y, 10.0])
        st.fx('440Flood', 'back', [sx * 2.6, 6.8, 0.05], aim=[sx * 2.0, 3.4, 6.0])
    for k in range(4):
        st.tube('8Tube', [-6.2 + k * 4.1 - 1.2, RISER_FRONT - 0.3, 0.05], [-6.2 + k * 4.1 + 1.2, RISER_FRONT - 0.3, 0.05])
    for k in range(7):
        st.tube('4Tube', [-0.55 + 0, st.cy1 - 0.2 - 0 * k, 0.05], [0.55, st.cy1 - 0.2, 0.05]) if False else \
            st.tube('4Tube', [-xs + 0.4, ys[0] - 1.2 - k * 2.3, 0.05], [-xs + 0.4, ys[0] - 2.4 - k * 2.3, 0.05]) if k < 4 else \
            st.tube('4Tube', [xs - 0.4, ys[0] - 1.2 - (k - 4) * 2.3, 0.05], [xs - 0.4, ys[0] - 2.4 - (k - 4) * 2.3, 0.05])
    st.projectors = [[0, 10.5, 3.0], [-xs + 1.0, st.cy0 - 1.0, 3.0], [xs - 1.0, st.cy0 - 1.0, 3.0]]
    st.proj_targets = [{'scrim': True, 'span': [0, 1]}, {'membranes': True, 'sails': 'none'}, {'membranes': True, 'sails': 'none'}]
    st.checks += ["The two 42′ ridge masts are beyond boom pole: they need aluminium truss towers or a rented mast.",
                  'The ridge cable carries every arch: it is the critical load in this design.'] + STD_CHECKS
    return st


def manta():
    st = Stage('im08_manta', 'I8 · Manta', BIG,
               "One huge white membrane glides over the crowd like a manta ray: its head rises 38′ over the DJ, its wings sweep out "
               "and down to 18′ over the sides, and its tail trails off past the back of the crowd at 16′. It ripples gently across "
               "its span. Under the head, the scrim stands behind the DJ, and the twelve triangles hang from the wing edges as fins.")
    headZ, wingZ, tailZ = 38 * FT, 18 * FT, 16 * FT
    W = st.cx1 + 2.0
    yH, yT = 2.8, st.cy0 - 2.5
    st.post('HL', -6.8, yH, headZ + 0.3, out=[-0.3, 1, 0])
    st.post('HR', 6.8, yH, headZ + 0.3, out=[0.3, 1, 0])
    ywing = (st.cy1 + st.cy0) / 2 + 1.5
    st.post('WL', -(W + 0.4), ywing, wingZ + 0.3, out=[-1, 0, 0])
    st.post('WR', W + 0.4, ywing, wingZ + 0.3, out=[1, 0, 0])
    st.post('T', 0.0, yT - 0.5, tailZ + 0.3, out=[0, -1, 0])

    def ray(u, v):
        # u across (-1..1), v from head (0) to tail (1)
        s = 2 * u - 1
        width = W * (math.sin(math.pi * min(1.0, v * 1.25)) ** 0.7) * (1 - 0.35 * v) + 6.8 * (1 - v) ** 2
        x = s * width
        y = yH + (yT - yH) * v
        zc = headZ + (tailZ - headZ) * (v ** 0.8)
        z = zc - (zc - wingZ) * abs(s) ** 1.6 * min(1, v * 3) + 0.6 * math.sin(3 * math.pi * u + 2 * v)
        return [x, y, max(z, wingZ - 0.4)]
    st.membrane('Manta', ray, 'solid', "1 white flame-retardant membrane, about 110′ × 90′, custom cut, with edge cables and 5 corner plates")
    for nm in ('head L', 'head R', 'wing L', 'wing R', 'tail'):
        st.cables.append((f'{nm} tie-in', 12.0))
    scrim_backdrop(st, y=3.6, bottom=0.6)
    # wing-edge fins
    for k in range(12):
        side = -1 if k < 6 else 1
        j = k % 6
        size = 'L' if j < 3 else 'S'
        base, height = SAIL_DIMS[size]
        v = 0.2 + j * 0.12
        p = ray(0.0 if side < 0 else 1.0, v)
        p2 = ray(0.0 if side < 0 else 1.0, v + 0.06)
        p[2] -= 0.3
        p2[2] -= 0.3
        drop = min(height * 0.85, min(p[2], p2[2]) - CLEAR_OVER_CROWD - 0.3)
        st.sail_hang(f'{size}{j + 1 if size == "L" else j - 2}{"ab"[side > 0]}', size, p, p2, drop, twist=-side * 0.6)
    st.dj_basics()
    st.beams([[-W + 1.0, st.cy1 - 1.0, 0.3], [W - 1.0, st.cy1 - 1.0, 0.3], [-W + 1.0, ywing, 0.3], [W - 1.0, ywing, 0.3],
              [-W + 1.0, st.cy0 + 1.5, 0.3], [W - 1.0, st.cy0 + 1.5, 0.3], [-3.4, 1.4, 0.3], [3.4, 1.4, 0.3]])
    st.uplight_sails([(s['id'], [math.copysign(W + 0.2, s['corners'][0][0]), s['corners'][0][1], 0.05]) for s in st.sails])
    for sx in (-1, 1):
        st.fx('440Flood', 'wash', [sx * (W - 0.5), st.cy1 - 0.5, 0.1], aim=[sx * 4.0, ywing, 9.0])
        st.fx('440Flood', 'wash', [sx * (W - 0.5), st.cy0 + 0.5, 0.1], aim=[sx * 4.0, ywing - 4, 7.0])
        st.fx('440Flood', 'back', [sx * 2.6, 6.6, 0.05], aim=[sx * 2.0, 3.6, 6.0])
    for k in range(4):
        st.tube('8Tube', [-5.0 + k * 3.3 - 1.2, RISER_FRONT - 0.3, 0.05], [-5.0 + k * 3.3 + 1.2, RISER_FRONT - 0.3, 0.05])
    for k in range(7):
        a = math.radians(-90 + k * 30)
        st.tube('4Tube', [math.sin(a) * 4.2, 2.8 + math.cos(a) * 0.4, 0.05], [math.sin(a) * 5.3, 2.8 + math.cos(a) * 0.6, 0.05])
    st.projectors = [[0, st.cy0 - 4.0, 3.5], [-W + 1.0, -3.6, 2.5], [W - 1.0, -3.6, 2.5]]
    st.proj_targets = [{'membranes': True}, {'scrim': True, 'span': [0, 0.55]}, {'scrim': True, 'span': [0.45, 1]}]
    st.checks += ["The 38′ head masts are beyond boom pole: aluminium truss towers or rented masts.",
                  'A membrane this big is a tensile structure: it must be designed and patterned by a tensile-fabric company.'] + STD_CHECKS
    return st


def constellation():
    st = Stage('im09_constellation', 'I9 · Constellation', BIG,
               "A spider's web over the field: twelve cables radiate from a 40′ tower behind the DJ to masts round the crowd, crossed by "
               "two rings of cable. Twenty-four triangles sit in the web's cells at different tilts, like a constellation you walk "
               "under. The tower is wrapped by the scrim on two sides as the backdrop, with the 8′ tubes climbing it.")
    hub = [0, 3.0, 40 * FT]
    st.post('TOWER', 0, 3.0, 40 * FT + 0.3, out=[0, 1, 0])
    outer = []
    n = 10
    xo, yb = st.cx1 + 2.0, st.cy0 - 2.0
    ring = [(-xo, st.cy1 - 1.0), (-xo, (st.cy1 + st.cy0) / 2), (-xo, st.cy0 + 1.5),
            (-10.0, yb), (-3.4, yb), (3.4, yb), (10.0, yb),
            (xo, st.cy0 + 1.5), (xo, (st.cy1 + st.cy0) / 2), (xo, st.cy1 - 1.0)]
    for k, (x, y) in enumerate(ring):
        outer.append(st.post(f'K{k + 1}', x, y, 24 * FT + 0.3, guys=3))
    spokes = [st.cable(f'spoke {k + 1}', hub, [o[0], o[1], 24 * FT], sag=0.8, n=16) for k, o in enumerate(outer)]
    rings = []
    for ri, t in enumerate((0.45, 0.78)):
        pts = [st.on(s, t) for s in spokes]
        for k in range(n - 1):
            rings.append(st.cable(f'ring {ri + 1}.{k + 1}', pts[k], pts[k + 1], sag=0.3, n=4))
    import random
    rng = random.Random(9)
    sizes = ['S', 'L'] * 6 + ['XL'] * 12
    k = 0
    cells = []
    for i in range(n - 1):
        for (t0, t1) in ((0.3, 0.45), (0.45, 0.78), (0.78, 0.95)):
            cells.append((i, t0, t1))
    rng.shuffle(cells)
    for (i, t0, t1) in cells[:24]:
        size = sizes[k]
        a = st.on(spokes[i], t0 + 0.02)
        b = st.on(spokes[i + 1], t0 + 0.02)
        c = lerp(st.on(spokes[i], t1 - 0.02), st.on(spokes[i + 1], t1 - 0.02), rng.uniform(0.3, 0.7))
        dz = rng.uniform(0.5, 2.5)
        corners = [[a[0], a[1], a[2] - 0.3], [b[0], b[1], b[2] - 0.3], [c[0], c[1], c[2] - dz]]
        if size != 'XL':
            mid = lerp(corners[0], corners[1], 0.5)
            base, height = SAIL_DIMS[size]
            e = norm(sub(corners[1], corners[0]))
            corners[0] = add(mid, scale(e, -base / 2))
            corners[1] = add(mid, scale(e, base / 2))
            corners[2] = lerp(mid, corners[2], min(1, height / dist(mid, corners[2])))
        sid = f'{size}{k + 1}'
        st.sail(sid, size, corners, [(0, 'up', a), (1, 'up', b), (2, 'up', c)])
        k += 1
    # scrim folded round the tower's front as a V backdrop
    st.post('SL', -6.6, 2.0, 32 * FT, out=[-1, 0.6, 0], guys=3)
    st.post('SR', 6.6, 2.0, 32 * FT, out=[1, 0.6, 0], guys=3)
    st.cable('scrim head L', [-6.6, 2.0, 9.7], [0, 3.0 + 0.3, 9.7], sag=0.05, n=2)
    st.cable('scrim head R', [0, 3.3, 9.7], [6.6, 2.0, 9.7], sag=0.05, n=2)
    st.scrim_grid(lambda u, v: [-6.1 + 12.2 * u, 2.0 + 1.1 * (1 - abs(2 * u - 1)), 0.5 + v * 9.0], True)
    for kk in range(4):
        ang = math.radians(45 + kk * 90)
        st.tube('8Tube', [0.5 * math.cos(ang), 3.0 + 0.5 * math.sin(ang), 0.4 + kk * 2.5], [0.5 * math.cos(ang), 3.0 + 0.5 * math.sin(ang), 2.8 + kk * 2.5], air=True)
    st.dj_basics()
    st.beams([[o[0] * 0.95, o[1] + (0.8 if o[1] < st.cy0 else 0), 0.3] for o in outer[1:9]])
    st.uplight_sails([(s['id'], [outer[min(n - 1, idx)][0] * 0.97, outer[min(n - 1, idx)][1], 3.2]) for idx, s in enumerate(st.sails[:12])])
    for o in (outer[0], outer[3], outer[6], outer[9]):
        st.fx('440Flood', 'wash', [o[0] * 0.95, o[1], 0.1], aim=[0, -10, 10.0])
    for sx in (-1, 1):
        st.fx('440Flood', 'back', [sx * 2.4, 6.4, 0.05], aim=[sx * 2.5, 2.5, 6.0])
    for kk in range(7):
        st.tube('4Tube', [-4.2 + kk * 1.4 - 0.55, RISER_FRONT - 0.25, 0.05], [-4.2 + kk * 1.4 + 0.55, RISER_FRONT - 0.25, 0.05])
    st.projectors = [[0, -3.6, 0.4], [-st.cx1 - 1.0, st.cy0 + 1.0, 2.8], [st.cx1 + 1.0, st.cy0 + 1.0, 2.8]]
    st.proj_targets = [{'scrim': True, 'span': [0, 1]}, {'sails': 'left'}, {'sails': 'right'}]
    st.checks += ["The 40′ tower is beyond boom pole: use an aluminium truss tower with outriggers.",
                  "P1 front-projects from the stage edge onto the scrim; a person on the riser will cast a shadow.",
                  "Only 12 of the 24 sails get an uplight (12 3BATs)."] + STD_CHECKS
    return st


def dunes():
    st = Stage('im10_dunes', 'I10 · Dunes', BIG,
               "Three long ribbons of gauze rise out of the ground behind the DJ, climb to 30′ and roll out over the whole field in "
               "slow waves, carried by cross cables between masts down both sides. From inside they read as dunes of light overhead; "
               "where they start, behind the booth, they are the backdrop. The twelve triangles stand in two rows along the outer "
               "edges as wind-blown markers.")
    xs = st.cx1 + 1.6
    n = 6
    ys = [2.0 - k * (2.0 - st.cy0 + 2.0) / (n - 1) for k in range(n)]
    heights = [30, 22, 28, 20, 26, 18]
    cross = []
    for k, (y, h) in enumerate(zip(ys, heights)):
        hh = h * FT
        if k == 0:
            a = st.post(f'D{k + 1}L', -9.0, y + 1.2, hh + 0.4, out=[-0.5, 1, 0], guys=3)
            b = st.post(f'D{k + 1}R', 9.0, y + 1.2, hh + 0.4, out=[0.5, 1, 0], guys=3)
        else:
            a = st.post(f'D{k + 1}L', -xs, y, hh + 0.4, out=[-1, 0, 0], guys=3)
            b = st.post(f'D{k + 1}R', xs, y, hh + 0.4, out=[1, 0, 0], guys=3)
        cross.append(st.cable(f'cross {k + 1}', [a[0], a[1], hh], [b[0], b[1], hh], sag=0.7, n=16))
    for ri, x0 in enumerate((-7.5, 0.0, 7.5)):
        wid = 6.1

        def ribbon(u, v, x0=x0, ri=ri):
            # v along: 0 on the ground behind the DJ, rising up the first cross cable, then rolling over the others
            if v < 0.12:
                w = v / 0.12
                y = 5.5 - 2.3 * w
                z = 0.3 + w * (heights[0] * FT - 0.3)
            else:
                w = (v - 0.12) / 0.88
                f = w * (n - 1)
                i = min(int(f), n - 2)
                tt = f - i
                y = ys[i] + (ys[i + 1] - ys[i]) * tt
                z0 = heights[i] * FT
                z1 = heights[i + 1] * FT
                z = z0 + (z1 - z0) * (0.5 - 0.5 * math.cos(math.pi * tt)) - 0.4
            x = x0 + (u - 0.5) * wid + 0.8 * math.sin(v * 7 + ri)
            return [x, y + (1.2 if v < 0.12 and False else 0), z]
        st.membrane(f'Ribbon {ri + 1}', ribbon, 'gauze')
    st.extra.append("3 gauze ribbons, 20′ wide × about 130′ long (flame-retardant)")
    for k in range(12):
        side = -1 if k < 6 else 1
        j = k % 6
        size = 'L' if j % 2 == 0 else 'S'
        base, height = SAIL_DIMS[size]
        y = st.cy1 - 1.5 - j * 3.0
        x = side * (st.cx1 + 0.9)
        lean = side * 0.9
        st.sail(f'{size}{j // 2 + 1}{"ab"[side > 0]}', size,
                [[x, y - base / 2, 0.3], [x, y + base / 2, 0.3], [x + lean, y, 0.3 + height]],
                [(0, 'down', [x, y - base / 2, 0]), (1, 'down', [x, y + base / 2, 0]), (2, 'up', [math.copysign(xs, side), ys[min(5, j + 1)], 4.0])])
    st.dj_basics()
    st.beams([[-xs + 0.6, y, 0.3] for y in ys[1:5]] + [[xs - 0.6, y, 0.3] for y in ys[1:5]])
    st.uplight_sails([(s['id'], [s['corners'][0][0] + (-0.9 if s['corners'][0][0] < 0 else 0.9), s['corners'][0][1] + 0.3, 0.05]) for s in st.sails])
    for sx in (-1, 1):
        st.fx('440Flood', 'wash', [sx * (xs - 0.4), ys[2], 0.1], aim=[0, ys[2], 8.0])
        st.fx('440Flood', 'wash', [sx * (xs - 0.4), ys[4], 0.1], aim=[0, ys[4], 7.0])
        st.fx('440Flood', 'back', [sx * 3.5, 7.0, 0.05], aim=[sx * 3.5, 4.0, 3.0])
    for k in range(4):
        st.tube('8Tube', [-5.5 + k * 3.7 - 1.2, 4.6, 0.05], [-5.5 + k * 3.7 + 1.2, 4.6, 0.05])
    for k in range(7):
        st.tube('4Tube', [-4.2 + k * 1.4 - 0.55, RISER_FRONT - 0.25, 0.05], [-4.2 + k * 1.4 + 0.55, RISER_FRONT - 0.25, 0.05])
    st.projectors = [[0, st.cy0 - 3.5, 3.0], [-xs + 1.0, -3.4, 2.5], [xs - 1.0, -3.4, 2.5]]
    st.proj_targets = [{'membranes': True}, {'membranes': True, 'sails': 'left'}, {'membranes': True, 'sails': 'right'}]
    st.extra.append('scrim not used in this design')
    st.checks += ['The ribbons need light battens or a cable at each edge so they keep their width between cables.'] + STD_CHECKS
    return st


DESIGNS = [ribcage, twisted_sky, halo, vortex, cloud_ceiling, wave, nave, manta, constellation, dunes]


def main():
    data = json.load(open(STAGES))
    data['stages'] = [s for s in data['stages'] if s.get('group') != GROUP]
    bad = 0
    out = []
    for make in DESIGNS:
        st = make()
        errs = st.check()
        js = st.to_json()
        out.append(js)
        status = 'ok' if not errs else f'{len(errs)} problem(s)'
        print(f"{st.title:28s} posts {len(st.posts):2d}  sails {len(st.sails):2d}  canopies {len(st.membranes)}  fixtures {len(st.fixtures):2d}  {status}")
        for e in errs:
            print('   -', e)
        bad += len(errs)
    data['stages'] += out
    if bad and '--force' not in sys.argv:
        print(f'{bad} problem(s): not written (use --force to write anyway)')
        return 1
    with open(STAGES, 'w') as f:
        json.dump(data, f, indent=1)  # the same layout as the rest of the file
    print(f"wrote {len(out)} stages to {os.path.relpath(STAGES)}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
