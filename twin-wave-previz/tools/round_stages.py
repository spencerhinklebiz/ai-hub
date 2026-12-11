#!/usr/bin/env python3
"""Ten Twin Wave stages in the round: the DJ in the middle, the crowd all around, and the
structure wrapped round the outside of the crowd. Nothing hangs over the crowd.

Writes them into data/previz_stages.json as the group "In the round (Dec 11)", replacing any
earlier copy of that group. Run from the twin-wave-previz folder:

    python3 tools/round_stages.py

Coordinates: metres, x right, y "upstage" (behind the DJ booth), z up; the riser is at the
origin. Rules from Spencer:
  - the DJ in the centre, the crowd all round
  - surround, not overhead: nothing over the crowd, posts and stakes only outside it
  - the scrim never in front or in the middle: here it is always out at the edge
  - moving heads mirrored left and right
  - 6 designs for a 60' x 40' crowd, 4 for a 100' x 60' crowd
  - the current kit plus extras, with what to buy listed per design

Every design is checked automatically: nothing stands in or hangs over the crowd, guy stakes
stay out of it, and the structure surrounds it (fabric in every eighth of the compass round
the DJ). Loads, sag and wind are NOT engineered here: each design says what to check.
"""

import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from immersive_stages import (  # noqa: E402  (the shared building blocks)
    Stage, FT, SAIL_DIMS, KIT, r4, lerp, dist, add, sub, scale, norm, cross,
)

HERE = os.path.dirname(os.path.abspath(__file__))
STAGES = os.path.join(HERE, '..', 'data', 'previz_stages.json')
GROUP = 'In the round (Dec 11)'

RISER = {'cx': 0.0, 'cy': 0.0, 'w': 2.4384, 'd': 2.4384, 'h': 1.2192}
DJ_Y = 0.0
KEEP = (3.4, 2.6)          # half sizes of the clear zone round the riser (riser, stacks, a barrier gap)
MED = (60, 40)
BIG = (100, 60)
STD_CHECKS = [
    'Mast, cable and anchor loads, fabric tension and wind need a rigger or engineer: none of this is calculated.',
    'Walls of fabric round a crowd must be flame-retardant (certificate), and the gaps between them are the '
    'exits: check the count and width against the venue\'s occupancy.',
    'In the round the DJ faces one way: the people behind the booth see their back. Turn the booth, or '
    'put the DJ on a turntable riser, if that matters for the show.',
]


class RoundStage(Stage):
    def __init__(self, key, title, crowd_ft, idea):
        super().__init__(key, title, crowd_ft, idea)
        w, d = self.crowd['w'], self.crowd['d']
        self.cx0, self.cx1 = -w / 2, w / 2
        self.cy0, self.cy1 = -d / 2, d / 2
        self.stacks = [[-2.2, 0.3, 0.0], [2.2, 0.3, 0.0]]

    # the crowd is the rectangle round the riser, minus the clear zone in the middle
    def in_crowd(self, x, y, margin=0.0):
        inside = self.cx0 - margin < x < self.cx1 + margin and self.cy0 - margin < y < self.cy1 + margin
        clear = abs(x) < KEEP[0] - margin and abs(y) < KEEP[1] - margin
        return inside and not clear

    def membrane(self, mid, fn, kind='solid', area_note=''):
        super().membrane(mid, fn, kind)
        m = self.membranes[-1]
        P = m['points']
        area = 0.0
        for i in range(len(P) - 1):
            for j in range(len(P[0]) - 1):
                a, b, c, e = P[i][j], P[i + 1][j], P[i + 1][j + 1], P[i][j + 1]
                area += 0.5 * (veclen(cross(sub(b, a), sub(c, a))) + veclen(cross(sub(c, a), sub(e, a))))
        m['area'] = area

    # ---------- lighting (Spencer's owned rig) ----------
    def dj_basics(self):
        """Pars on the DJ (key from the front corners, rim from behind) and the riser uplights."""
        h, f = RISER['h'], -RISER['d'] / 2
        for sx in (-1, 1):
            self.fx('32Par', 'djkey', [sx * 1.6, f - 0.45, 2.6])
        for sx in (-1, 1):
            self.fx('32Par', 'djrim', [sx * 1.1, -f + 0.4, 2.7])
        for sx in (-1, 1):
            self.fx('9BAT', 'riser', [sx * 0.8, f - 0.25, 0.05], aim=[sx * 0.6, 0.0, h + 1.6])

    def beams_mirrored(self, left):
        """8 moving beams from 4 positions on the left (x < 0), mirrored to the right. Group A is the
        left side, group B the right, so A and B move as mirror images."""
        assert len(left) == 4 and all(p[0] < 0 for p in left)
        self.beams(list(left) + [[-p[0], p[1], p[2]] for p in left])

    def beams_round_riser(self):
        """The default: four in front of the riser and four behind it, on 8'-6" stands in the clear zone,
        so the beams start above head height and never cross the crowd at eye level."""
        self.beams_mirrored([[-2.6, -2.35, 2.6], [-0.9, -2.35, 2.6], [-2.6, 2.35, 2.6], [-0.9, 2.35, 2.6]])
        self.extra.append('8 crank or tripod stands (8\'-6\" with a yoke clamp) for the moving heads round the booth')

    def floor_ring(self):
        """The seven 4' tubes on the floor in a ring round the riser (inside the clear zone)."""
        for deg in (-90, -60, -120, -30, -150, 60, 120):
            a = math.radians(deg)
            c = [1.95 * math.cos(a), 1.95 * math.sin(a), 0.05]
            t = [-math.sin(a) * 0.55, math.cos(a) * 0.55, 0]
            self.tube('4Tube', sub(c, t), add(c, t))

    def floods_round(self, targets, behind_scrim=None):
        """Six 440 floods. Four stand at the corners of the clear zone, aimed out at `targets` (four
        points, front-left, front-right, back-left, back-right). The other two backlight the scrim
        from behind (behind_scrim = its y), or wash the left and right walls from the clear zone."""
        for (sx, sy), t in zip(((-1, -1), (1, -1), (-1, 1), (1, 1)), targets):
            self.fx('440Flood', 'wash', [sx * 3.0, sy * 2.3, 0.1], aim=t)
        if behind_scrim is not None:
            for sx in (-1, 1):
                self.fx('440Flood', 'back', [sx * 3.0, behind_scrim + 2.6, 0.05], aim=[sx * 1.5, behind_scrim, 5.0])
        else:
            for sx in (-1, 1):
                self.fx('440Flood', 'side', [sx * 3.1, 0.0, 0.1], aim=[sx * (self.cx1 + 2), 0.0, 3.0])

    def uplight(self, group, pos, aim, sail=None):
        self.fx('3BAT', group, pos, aim=aim, sail=sail)

    # ---------- checks ----------
    def check(self):
        errs = []
        for p in self.posts:
            x, y, _ = p['base']
            if self.in_crowd(x, y, 0.9):
                errs.append(f"post {p['id']} stands in the crowd")
            for _, g in p['guys']:
                if self.in_crowd(g[0], g[1], 0.3):
                    errs.append(f"post {p['id']} guy stake lands in the crowd")
        fabric = []   # every fabric point, for the over-the-crowd and surround checks
        for s in self.sails:
            fabric += [(f"sail {s['id']}", c) for c in s['corners']]
            fabric.append((f"sail {s['id']}", [sum(c[i] for c in s['corners']) / 3 for i in range(3)]))
            for l in s['lines']:
                if l['kind'] == 'down' and self.in_crowd(l['to'][0], l['to'][1]):
                    errs.append(f"sail {s['id']} ties down into the crowd")
        for m in self.membranes:
            fabric += [(f"wall {m['id']}", p) for row in m['points'] for p in row]
        if self.scrim:
            fabric += [('scrim', p) for row in self.scrim['points'] for p in row]
        seen = set()
        for name, p in fabric:
            if self.in_crowd(p[0], p[1]) and name not in seen:
                seen.add(name)
                errs.append(f'{name} is over the crowd')
        for rp in self.ropes:
            if any(self.in_crowd(p[0], p[1]) for p in rp):
                errs.append('a cable crosses over the crowd')
                break
        for f in self.fixtures:
            p = f.get('pos') or lerp(f['a'], f['b'], 0.5)
            if self.in_crowd(p[0], p[1], 0.2):
                errs.append(f"{f['kind']} {f['group']} is in the crowd")
        for t in self.tubes:
            if self.in_crowd(*lerp(t['a'], t['b'], 0.5)[:2], 0.2):
                errs.append('an air tube is in the crowd')
        # surround: fabric in every eighth of the compass round the DJ
        octs = set()
        for _, p in fabric:
            octs.add(int(((math.atan2(p[1], p[0]) + math.pi) / (math.pi / 4))) % 8)
        if len(octs) < 8:
            errs.append(f'the walls only cover {len(octs)} of 8 directions round the crowd')
        ids = [s['id'] for s in self.sails] + [m['id'] for m in self.membranes]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            errs.append(f'duplicate fabric ids {dupes}')
        n = {k: sum(1 for f in self.fixtures if f['kind'] == k) for k in ('300Beam', 'MovingBeam', '3BAT', '440Flood', '32Par', '9BAT', '8Tube', '4Tube')}
        want = {'300Beam': 2, 'MovingBeam': 6, '3BAT': 12, '440Flood': 6, '32Par': 4, '9BAT': 2, '8Tube': 4, '4Tube': 7}
        for k, v in want.items():
            if n[k] != v:
                errs.append(f'{n[k]} {k} (the rig has {v})')
        return errs

    def parts(self):
        out = super().parts()
        walls = [m for m in self.membranes]
        if walls:
            solid = sum(m['area'] for m in walls if m['kind'] != 'gauze')
            gauze = sum(m['area'] for m in walls if m['kind'] == 'gauze')
            if solid:
                out['buy'].append(f'white stretch spandex walls, about {solid / FT / FT:,.0f} sq ft in all, '
                                  f'sewn to the shapes in the stage file (with pole pockets or grommets)')
            if gauze:
                out['buy'].append(f'sharkstooth or bobbinet gauze, about {gauze / FT / FT:,.0f} sq ft in all, '
                                  f'with top and bottom pipe pockets')
        return out

    def to_json(self):
        parts = self.parts()
        areas = [m.pop('area', None) for m in self.membranes]
        self.parts = lambda: parts
        js = super().to_json()
        del self.parts
        js['parts'] = parts
        for m, a in zip(self.membranes, areas):
            m['area'] = a
        js.update({
            'group': GROUP, 'riser': RISER, 'dj_y': DJ_Y, 'layout': 'round',
            'crowd': {'w': round(self.crowd['w'], 4), 'd': round(self.crowd['d'], 4), 'round': True, 'keep': list(KEEP)},
        })
        js['cue']['name'] = self.title.split(' · ')[-1]
        return js


def veclen(a):
    return math.sqrt(sum(c * c for c in a))


class Path:
    """A closed rounded rectangle round the crowd, `m` metres outside its edge, corner radius `rc`.
    at(t) gives a point (z = 0) and the outward normal, t in [0, 1) by length, starting at the
    middle of the front edge (the side the booth faces) and going anticlockwise seen from above
    (front, then right, back, left)."""

    def __init__(self, st, m, rc=3.0):
        A, B = st.cx1 + m, st.cy1 + m
        rc = min(rc, A - 0.1, B - 0.1)
        pts = []
        # corners anticlockwise from front-right
        corners = [(A - rc, -B + rc, -90), (A - rc, B - rc, 0), (-A + rc, B - rc, 90), (-A + rc, -B + rc, 180)]
        pts.append((0.0, -B))
        for cx, cy, a0 in corners:
            for k in range(13):
                a = math.radians(a0 + k * 90 / 12)
                pts.append((cx + rc * math.cos(a), cy + rc * math.sin(a)))
        pts.append((0.0, -B))
        self.pts = pts
        self.cum = [0.0]
        for i in range(1, len(pts)):
            self.cum.append(self.cum[-1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
        self.length = self.cum[-1]

    def at(self, t):
        s = (t % 1.0) * self.length
        i = 1
        while i < len(self.cum) - 1 and self.cum[i] < s:
            i += 1
        a, b = self.pts[i - 1], self.pts[i]
        f = (s - self.cum[i - 1]) / max(self.cum[i] - self.cum[i - 1], 1e-9)
        p = [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, 0.0]
        tx, ty = b[0] - a[0], b[1] - a[1]
        L = math.hypot(tx, ty) or 1
        n = [ty / L, -tx / L, 0.0]   # anticlockwise travel: outward is to the right
        return p, n

    def left_half(self, n, skip=None):
        """n positions on the left half (x < 0), evenly spaced from front to back, mirrored later.
        `skip(p)` drops positions (for the scrim)."""
        out = []
        for k in range(n):
            t = 0.5 + (k + 0.5) / n * 0.5      # left half runs from the back (t 0.5) round to the front (t 1)
            p, nn = self.at(t)
            if skip and skip(p):
                continue
            out.append((t, p, nn))
        return out


def mirror(p):
    return [-p[0], p[1], p[2]]


def scrim_north(st, m=1.6, bottom=0.5):
    """The 40' x 30' scrim standing at the back edge (behind the DJ), on two 30' masts. Returns its y."""
    y = st.cy1 + m
    w, h = 40 * FT, 30 * FT
    top = bottom + h
    st.post('SL', -w / 2 - 0.3, y, top + 0.3, out=[-0.4, 1, 0])
    st.post('SR', w / 2 + 0.3, y, top + 0.3, out=[0.4, 1, 0])
    st.bar([-w / 2 - 0.3, y, top], [w / 2 + 0.3, y, top])
    st.scrim_grid(lambda u, v: [-w / 2 + u * w, y, bottom + v * h], True)
    # the 8' tubes stand up the scrim masts, facing in
    for sx in (-1, 1):
        x = sx * (w / 2 + 0.3) - sx * 0.35
        st.tube('8Tube', [x, y - 0.3, 0.1], [x, y - 0.3, 2.5])
        st.tube('8Tube', [x, y - 0.3, 2.6], [x, y - 0.3, 5.0])
    return y


def in_scrim_zone(y_scrim, pad=1.2):
    half = 20 * FT + pad
    return lambda p: p[1] > 0 and abs(p[0]) < half and p[1] > y_scrim - 4.0


def std_projectors(st, y_scrim=None, sides='sails'):
    """P1 (the G6900) rear-projects the scrim from 20' behind it, or the back walls if there's no scrim;
    the two short throws stand in the clear zone and throw across the crowd to the left and right walls."""
    if y_scrim is not None:
        st.projectors = [[0, y_scrim + 20 * FT, 2.2], [2.9, -0.6, 2.4], [-2.9, -0.6, 2.4]]
        st.proj_targets = [{'scrim': True, 'span': [0, 1]}, {sides: 'left'}, {sides: 'right'}]
        st.checks.append('P1 rear-projects onto the scrim from 20′ behind it.')
    else:
        st.projectors = [[0, -2.0, 2.6], [2.9, -0.6, 2.4], [-2.9, -0.6, 2.4]]
        st.proj_targets = [{'membranes': True}, {sides: 'left'}, {sides: 'right'}]
    st.checks.append('The short throws in the clear zone throw over the crowd\'s heads: raise them to 8′ or more '
                     'on stands so hands don\'t cut the image.')


def kit_sails_in_order():
    """The kit's 12 spandex triangles: 6 big, 6 small."""
    return ['L'] * 6 + ['S'] * 6


# =====================================================================================
# 60' x 40' crowd
# =====================================================================================

def corolla():
    st = RoundStage('rd01_corolla', 'R1 · Corolla', MED,
                    "Twelve white spandex petals stand round the crowd on 20′ masts like the petals of an open flower, "
                    "points up, leaning slightly outward, each lit from its foot. The scrim stands at the back edge behind the "
                    "booth as the one tall wall. From the middle of the crowd you see petals on every side, and the DJ in the "
                    "centre of them.")
    path = Path(st, 1.7, rc=3.5)
    ys = scrim_north(st)
    spots = path.left_half(7, skip=in_scrim_zone(ys))[:6]
    sizes = kit_sails_in_order()
    k = 0
    for side in (1, -1):
        for j, (t, p, n) in enumerate(spots):
            if side == 1:
                pp, nn = p, n
            else:
                pp, nn = mirror(p), [-n[0], n[1], 0]
            size = sizes[k % 12]
            base, height = SAIL_DIMS[size]
            H = 20 * FT
            mast = st.post(f'P{k + 1}', pp[0] + nn[0] * 0.5, pp[1] + nn[1] * 0.5, H, out=nn, guys=3)
            tan = [-nn[1], nn[0], 0]
            z0 = 3.0 if size == 'L' else 3.6
            bl = [pp[0] - tan[0] * base / 2, pp[1] - tan[1] * base / 2, z0]
            br = [pp[0] + tan[0] * base / 2, pp[1] + tan[1] * base / 2, z0]
            apex = [pp[0] + nn[0] * 0.45, pp[1] + nn[1] * 0.45, z0 + height * 0.97]
            sid = f'{size}{k + 1}'
            st.sail(sid, size, [bl, br, apex], [(0, 'up', [mast[0], mast[1], z0 - 0.2]), (1, 'up', [mast[0], mast[1], z0 - 0.2]),
                                                (2, 'up', [mast[0], mast[1], apex[2] + 0.4])])
            st.uplight(sid, [pp[0] + nn[0] * 0.8, pp[1] + nn[1] * 0.8, 0.1], [pp[0], pp[1], z0 + height * 0.45], sail=sid)
            k += 1
    st.dj_basics()
    st.beams_round_riser()
    st.floor_ring()
    st.floods_round([[-st.cx1, st.cy0 - 1, 4.0], [st.cx1, st.cy0 - 1, 4.0], [-st.cx1, st.cy1, 4.5], [st.cx1, st.cy1, 4.5]], behind_scrim=ys)
    std_projectors(st, ys, sides='sails')
    st.checks += ['Each petal hangs from its mast by three lines: the masts carry the fabric tension sideways, so guy them '
                  'toward the outside.'] + STD_CHECKS
    return st


def ripple():
    st = RoundStage('rd02_ripple', 'R2 · Ripple wall', MED,
                    "One continuous wall of white spandex wraps the crowd on three sides, rising and falling like a ripple "
                    "between 6′ and 17′ and swaying in and out in plan. It opens at the back for the scrim behind the booth and "
                    "at the two front corners for the way in. Twelve uplights graze it from its foot, and the two short throws "
                    "map it left and right, so the whole room becomes one moving surface.")
    path = Path(st, 1.8, rc=4.0)
    ys = scrim_north(st)
    # the wall runs anticlockwise from the front-right gap round to the scrim, and the mirror image on the left
    segs = [(0.03, 0.17), (0.17, 0.33), (0.67, 0.83), (0.83, 0.97)]
    k = 0
    def wall(t):
        p, n = path.at(t)
        sway = 0.45 * math.sin(t * 2 * math.pi * 7)
        h = 3.5 + 1.7 * math.sin(t * 2 * math.pi * 5 + 0.6)
        return p, n, sway, h
    for i, (t0, t1) in enumerate(segs):
        def fn(u, v, t0=t0, t1=t1):
            p, n, sway, h = wall(t0 + (t1 - t0) * u)
            return [p[0] + n[0] * sway, p[1] + n[1] * sway, 0.3 + v * h]
        st.membrane(f'W{i + 1}', fn, 'solid')
        for j in range(4):
            t = t0 + (t1 - t0) * j / 3
            p, n, sway, h = wall(t)
            st.post(f'W{i + 1}.{j + 1}', p[0] + n[0] * (sway + 0.25), p[1] + n[1] * (sway + 0.25), 0.3 + h + 0.3, out=n, guys=2, spread=0.5)
        for j in range(3):
            t = t0 + (t1 - t0) * (j + 0.5) / 3
            p, n, sway, h = wall(t)
            q = [p[0] + n[0] * sway, p[1] + n[1] * sway, 0.3 + h * 0.6]
            st.uplight(f'W{i + 1}', [p[0] + n[0] * (sway - 0.0) - n[0] * 0.0 + n[0] * 0.6, p[1] + n[1] * 0.6 + n[1] * sway, 0.1] if False else
                       [p[0] + n[0] * (sway + 0.7), p[1] + n[1] * (sway + 0.7), 0.1], q)
            k += 1
    st.dj_basics()
    st.beams_round_riser()
    st.floor_ring()
    st.floods_round([[-st.cx1 - 2, st.cy0, 3], [st.cx1 + 2, st.cy0, 3], [-st.cx1 - 2, st.cy1, 3], [st.cx1 + 2, st.cy1, 3]], behind_scrim=ys)
    std_projectors(st, ys, sides='membranes')
    st.checks += ['The uplights stand behind the wall and light it from the outside, so the crowd sees the glow through '
                  'the spandex, not the fixtures.'] + STD_CHECKS
    return st


def lanterns():
    st = RoundStage('rd03_lanterns', 'R3 · Lantern ring', MED,
                    "Ten glowing columns of white spandex, 18′ tall and 5′ across, stand round the crowd like a ring of paper "
                    "lanterns, each lit from inside by an uplight at its foot. The scrim stands at the back behind the booth. "
                    "Between the lanterns you see out; in colour they read as ten coloured flames round the room.")
    path = Path(st, 1.9, rc=4.0)
    ys = scrim_north(st)
    spots = path.left_half(6, skip=in_scrim_zone(ys))[:5]
    R, H = 0.75, 5.5
    k = 0
    for side in (1, -1):
        for t, p, n in spots:
            c = p if side == 1 else mirror(p)
            nn = n if side == 1 else [-n[0], n[1], 0]
            c = [c[0] + nn[0] * 0.4, c[1] + nn[1] * 0.4, 0]
            st.post(f'L{k + 1}', c[0], c[1], H + 0.4, out=nn, guys=3)
            st.membrane(f'L{k + 1}', lambda u, v, c=c: [c[0] + R * math.cos(2 * math.pi * u), c[1] + R * math.sin(2 * math.pi * u),
                                                        0.25 + v * H], 'solid')
            st.uplight(f'L{k + 1}', [c[0], c[1] + 0.3, 0.1], [c[0], c[1], H])
            k += 1
    # the last two uplights graze the scrim from its feet
    for sx in (-1, 1):
        st.uplight('scrim', [sx * 4.0, ys - 0.8, 0.1], [sx * 3.0, ys, 6.0])
    st.dj_basics()
    st.beams_round_riser()
    st.floor_ring()
    st.floods_round([[-st.cx1 - 2, st.cy0 - 1, 3], [st.cx1 + 2, st.cy0 - 1, 3], [-st.cx1 - 2, st.cy1, 3], [st.cx1 + 2, st.cy1, 3]], behind_scrim=ys)
    std_projectors(st, ys, sides='membranes')
    st.checks += ['Each lantern is a spandex tube on a mast with a hoop top and bottom; weight the bottom hoop so wind '
                  'doesn\'t lift it.'] + STD_CHECKS
    return st


def fins():
    st = RoundStage('rd04_fins', 'R4 · Twisted fins', MED,
                    "Eighteen tall fins of white spandex stand edge-on round the crowd, each one twisted a quarter turn from "
                    "foot to top. From the middle you see them as slivers; as you walk round they open and close like a "
                    "turning louvre. Light grazing across them makes bands of colour twist up each fin. The scrim stands at "
                    "the back behind the booth.")
    path = Path(st, 1.7, rc=4.0)
    ys = scrim_north(st)
    spots = path.left_half(11, skip=in_scrim_zone(ys))[:9]
    W, H, TW = 1.3, 5.2, math.radians(80)
    k = 0
    up_left = 6
    for side in (1, -1):
        for j, (t, p, n) in enumerate(spots):
            c = p if side == 1 else mirror(p)
            nn = n if side == 1 else [-n[0], n[1], 0]
            a0 = math.atan2(nn[1], nn[0])
            tw = TW if side == 1 else -TW     # mirrored twist
            def fn(u, v, c=c, a0=a0, tw=tw):
                a = a0 + tw * (v - 0.5)
                s = (u - 0.5) * W
                return [c[0] + nn_shift(c, a0)[0] + s * math.cos(a), c[1] + nn_shift(c, a0)[1] + s * math.sin(a), 0.3 + v * H]
            st.membrane(f'F{k + 1}', fn, 'solid')
            st.post(f'F{k + 1}', c[0] + math.cos(a0) * 0.75, c[1] + math.sin(a0) * 0.75, H + 0.5, out=nn, guys=2, spread=0.5)
            if j < up_left:
                st.uplight(f'F{k + 1}', [c[0] + math.cos(a0) * 1.1 + math.sin(a0) * 0.6, c[1] + math.sin(a0) * 1.1 - math.cos(a0) * 0.6, 0.1],
                           [c[0] + math.cos(a0) * 0.75, c[1] + math.sin(a0) * 0.75, H * 0.6])
            k += 1
    st.dj_basics()
    st.beams_round_riser()
    st.floor_ring()
    st.floods_round([[-st.cx1 - 2, st.cy0 - 1, 3], [st.cx1 + 2, st.cy0 - 1, 3], [-st.cx1 - 2, st.cy1, 3], [st.cx1 + 2, st.cy1, 3]], behind_scrim=ys)
    std_projectors(st, ys, sides='membranes')
    st.checks += ['Each fin is a sewn spandex panel between a pole pocket on its mast and a batten on its outer edge; the '
                  'twist comes from turning the top batten.'] + STD_CHECKS
    return st


def nn_shift(c, a0, off=0.75):
    """Fins pivot round a line 0.75 m outside the path, so their inner edges stay clear of the crowd."""
    return [math.cos(a0) * off, math.sin(a0) * off]


def crown():
    st = RoundStage('rd05_crown', 'R5 · Crown', MED,
                    "A jagged crown of white shade-sail triangles rings the crowd: tall 22′ masts alternate with short 10′ "
                    "masts, and the sails zig-zag between them, points up to the tall masts and points down to the short ones, "
                    "so the skyline round the room is a row of teeth. The eight moving heads stand on top of the tall masts "
                    "and fire inward and up. The scrim stands at the back behind the booth.")
    path = Path(st, 1.7, rc=4.0)
    ys = scrim_north(st)
    # masts on the left half from the back corner round to the front middle: tall, short, tall, ...
    n = 10
    left = []
    for k in range(n):
        t = 0.5 + (k + 0.5) / n * 0.5
        p, nn = path.at(t)
        if in_scrim_zone(ys)(p):
            continue
        left.append((p, nn))
    left = left[:9]
    tall = []
    def masts(seq, side):
        out = []
        for k, (p, nn) in enumerate(seq):
            pp = p if side == 1 else mirror(p)
            n2 = nn if side == 1 else [-nn[0], nn[1], 0]
            is_tall = k % 2 == 0
            H = (22 if is_tall else 10) * FT
            q = [pp[0] + n2[0] * 0.3, pp[1] + n2[1] * 0.3, 0]
            st.post(f'{"T" if is_tall else "s"}{side}{k + 1}'.replace('-1', 'L').replace('1', 'R', 1), q[0], q[1], H, out=n2, guys=3)
            out.append((q, H, is_tall, n2))
        return out
    sides = {1: masts(left, 1), -1: masts(left, -1)}
    k = 0
    for side, ms in sides.items():
        for i in range(len(ms) - 1):
            (a, Ha, ta, na), (b, Hb, tb, nb) = ms[i], ms[i + 1]
            # a point-up sail from the short mast's foot zone to the tall mast's top, and a point-down one back
            tall_m, short_m = (a, b) if ta else (b, a)
            Ht, Hs = (Ha, Hb) if ta else (Hb, Ha)
            up_apex = [tall_m[0], tall_m[1], Ht - 0.3]
            base_s = [short_m[0], short_m[1], Hs - 0.2]
            low_t = [tall_m[0], tall_m[1], 1.0]
            sid = f'C{k + 1}'
            st.sail(sid, 'XL', [low_t, base_s, up_apex], [(0, 'up', low_t), (1, 'up', base_s), (2, 'up', up_apex)])
            k += 1
    for i, s in enumerate(st.sails[:6] + st.sails[len(st.sails) // 2: len(st.sails) // 2 + 6]):
        c = [sum(p[j] for p in s['corners']) / 3 for j in range(3)]
        nrm = norm([c[0], c[1], 0])
        st.uplight(s['id'], [c[0] + nrm[0] * 1.0, c[1] + nrm[1] * 1.0, 0.1], c, sail=s['id'])
    # movers on the tall masts, mirrored
    talls = [q for (q, H, t, n2) in sides[1] if t][:4]
    st.beams_mirrored([[-abs(q[0]) if q[0] != 0 else -0.5, q[1], 22 * FT + 0.2] for q in talls])
    st.dj_basics()
    st.floor_ring()
    st.floods_round([[-st.cx1 - 2, st.cy0 - 1, 5], [st.cx1 + 2, st.cy0 - 1, 5], [-st.cx1 - 2, st.cy1, 5], [st.cx1 + 2, st.cy1, 5]], behind_scrim=ys)
    std_projectors(st, ys, sides='sails')
    st.checks += ['The moving heads sit on top of the tall masts: use a mast-top plate and a safety, and check the mast '
                  'takes the head\'s weight at 22′.'] + STD_CHECKS
    return st


def arcade():
    st = RoundStage('rd06_arcade', 'R6 · Arcade', MED,
                    "A colonnade of pointed arches stands round the crowd, each arch filled with a sheet of gauze like a "
                    "window, so projection and colour hang in the arches while you still see through them to the night. "
                    "The arches stand on 12′ posts and peak at 19′. The scrim closes the back behind the booth as the tallest "
                    "window of all.")
    path = Path(st, 1.8, rc=4.0)
    ys = scrim_north(st)
    n = 12
    left = []
    for k in range(n + 1):
        t = 0.5 + k / n * 0.5
        p, nn = path.at(t)
        if in_scrim_zone(ys, pad=0.3)(p):
            continue
        left.append((p, nn))
    Hs, Hp = 12 * FT, 19 * FT
    def build(side):
        pts = []
        for k, (p, nn) in enumerate(left):
            pp = p if side == 1 else mirror(p)
            n2 = nn if side == 1 else [-nn[0], nn[1], 0]
            if side == -1 and abs(pp[0]) < 0.05:
                pts.append(pp)     # the front-middle post is shared
                continue
            st.post(f'A{"R" if side == 1 else "L"}{k + 1}', pp[0], pp[1], Hs, out=n2, guys=2, spread=0.5)
            pts.append(pp)
        return pts
    ups = 0
    for side in (1, -1):
        pts = build(side)
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            m = lerp(a, b, 0.5)
            m[2] = Hp
            st.bar([a[0], a[1], Hs], m)
            st.bar(m, [b[0], b[1], Hs])
            def fn(u, v, a=a, b=b):
                p = lerp(a, b, u)
                top = Hs + (Hp - Hs) * (1 - abs(2 * u - 1)) ** 0.8
                return [p[0], p[1], 0.4 + v * (top - 0.5)]
            aid = f'A{"R" if side == 1 else "L"}{i + 1}'
            st.membrane(aid, fn, 'gauze')
            if ups < 12 and i % 1 == 0 and len([f for f in st.fixtures if f['kind'] == '3BAT']) < 12 and i < 6:
                nrm = norm([m[0], m[1], 0])
                st.uplight(aid, [m[0] + nrm[0] * 0.8, m[1] + nrm[1] * 0.8, 0.1], [m[0], m[1], 4.0])
    st.dj_basics()
    st.beams_round_riser()
    st.floor_ring()
    st.floods_round([[-st.cx1 - 2, st.cy0 - 1, 3], [st.cx1 + 2, st.cy0 - 1, 3], [-st.cx1 - 2, st.cy1, 3], [st.cx1 + 2, st.cy1, 3]], behind_scrim=ys)
    std_projectors(st, ys, sides='membranes')
    st.checks += ['Each arch is two boom-pole sections joined at the peak with a swivel coupler; the gauze hangs from the '
                  'arch on ties and is weighted at the bottom.'] + STD_CHECKS
    return st


# =====================================================================================
# 100' x 60' crowd
# =====================================================================================

def light_box():
    st = RoundStage('rd07_lightbox', 'R7 · Light box', BIG,
                    "Four walls of projection gauze box in the crowd: the scrim behind the booth, a long gauze wall across the "
                    "front split by the entrance, and a gauze wall down each end. The corners stay open as exits. All three "
                    "projectors map the walls, so the crowd stands inside a room of moving image, with the DJ in the middle.")
    ys = scrim_north(st, m=2.0)
    H = 24 * FT
    m = 2.0
    yf = st.cy0 - m
    xe = st.cx1 + m
    walls = [
        ('front-L', [-st.cx1 + 1.0, yf], [-1.8, yf]),
        ('front-R', [1.8, yf], [st.cx1 - 1.0, yf]),
        ('end-L', [-xe, st.cy0 + 1.0], [-xe, st.cy1 - 1.0]),
        ('end-R', [xe, st.cy1 - 1.0], [xe, st.cy0 + 1.0]),
        ('back-L', [-st.cx1 + 1.0, ys], [-20 * FT - 1.2, ys]),
        ('back-R', [20 * FT + 1.2, ys], [st.cx1 - 1.0, ys]),
    ]
    for wid, a, b in walls:
        hh = H if not wid.startswith('back') else 16 * FT
        a3, b3 = [a[0], a[1], 0], [b[0], b[1], 0]
        out = norm([(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, 0])
        st.post(f'{wid}.1', a[0] + out[0] * 0.2, a[1] + out[1] * 0.2, hh + 0.4, out=out, guys=3)
        st.post(f'{wid}.2', b[0] + out[0] * 0.2, b[1] + out[1] * 0.2, hh + 0.4, out=out, guys=3)
        st.cable(f'{wid} top', [a[0], a[1], hh + 0.2], [b[0], b[1], hh + 0.2], sag=0.0, n=4)
        st.membrane(wid, lambda u, v, a3=a3, b3=b3, hh=hh: add(lerp(a3, b3, u), [0, 0, 0.5 + v * (hh - 0.4)]), 'gauze')
    ups = [('front-L', -8.0), ('front-L', -4.0), ('front-R', 4.0), ('front-R', 8.0), ('end-L', -3.0), ('end-L', 3.0),
           ('end-R', -3.0), ('end-R', 3.0), ('back-L', -11.0), ('back-R', 11.0)]
    for wid, s in ups:
        if wid.startswith('front'):
            st.uplight(wid, [s, yf - 0.8, 0.1], [s, yf, 4.0])
        elif wid.startswith('end'):
            x = -xe if wid.endswith('L') else xe
            st.uplight(wid, [x + (-0.8 if x < 0 else 0.8), s, 0.1], [x, s, 4.0])
        else:
            st.uplight(wid, [s, ys + 0.8, 0.1], [s, ys, 3.5])
    for sx in (-1, 1):
        st.uplight('scrim', [sx * 4.0, ys - 0.8, 0.1], [sx * 3.0, ys, 6.0])
    st.dj_basics()
    st.beams_round_riser()
    st.floor_ring()
    st.floods_round([[-xe, yf, 4], [xe, yf, 4], [-xe, ys, 4], [xe, ys, 4]], behind_scrim=ys)
    st.projectors = [[0, ys + 20 * FT, 2.2], [3.0, -0.6, 2.6], [-3.0, -0.6, 2.6]]
    st.proj_targets = [{'scrim': True, 'span': [0, 1]}, {'membranes': 'left'}, {'membranes': 'right'}]
    st.checks += ['P1 rear-projects onto the scrim from 20′ behind it. P2 and P3 cover the left and right halves of the '
                  'gauze walls: a wall this long needs blending or more projectors to be fully covered.',
                  'The short throws in the clear zone throw over the crowd\'s heads: raise them to 8′ or more.'] + STD_CHECKS
    return st


def canyon():
    st = RoundStage('rd08_canyon', 'R8 · Canyon', BIG,
                    "Two tall walls of white spandex run the length of the crowd in front and behind the booth like canyon "
                    "walls, low at the ends and rising to 30′ in the middle, curving in and out like eroded rock. The ends "
                    "are closed by low 8′ walls with gaps for the way in. Uplights rake up the walls and the projectors map "
                    "them, so the crowd stands in a lit gorge with the DJ at its centre.")
    m = 2.0
    for side, y0 in (('back', st.cy1 + m), ('front', st.cy0 - m)):
        sgn = 1 if side == 'back' else -1
        for half in (-1, 1):
            def fn(u, v, half=half, y0=y0, sgn=sgn):
                x = half * (0.4 + u * (st.cx1 + 0.6))
                f = abs(x) / (st.cx1 + 1)
                h = 9.2 - 6.2 * f ** 1.6
                y = y0 + sgn * (0.9 * math.sin(x * 0.55) ** 2 + 0.4 * f)
                return [x, y, 0.3 + v * h]
            wid = f'{"B" if side == "back" else "F"}{"L" if half < 0 else "R"}'
            st.membrane(wid, fn, 'solid')
            for k in range(5):
                u = k / 4
                p = fn(u, 1.0)
                st.post(f'{wid}{k + 1}', p[0], p[1] + sgn * 0.4, p[2] + 0.3, out=[0, sgn, 0], guys=3)
            for k in range(2):
                u = 0.2 + 0.45 * k
                p = fn(u, 0.0)
                st.uplight(wid, [p[0], p[1] + sgn * 0.8, 0.1], [p[0], p[1], 5.0])
    for half in (-1, 1):
        x0 = half * (st.cx1 + m)
        for part, (ya, yb) in enumerate(((st.cy0 - 1.0, -1.6), (1.6, st.cy1 + 1.0))):
            wid = f'E{"L" if half < 0 else "R"}{part + 1}'
            st.membrane(wid, lambda u, v, x0=x0, ya=ya, yb=yb: [x0 + half * 0.5 * math.sin(math.pi * u), ya + (yb - ya) * u, 0.3 + v * 2.2], 'solid')
            st.post(f'{wid}a', x0 + half * 0.3, ya, 2.8, out=[half, 0, 0], guys=2)
            st.post(f'{wid}b', x0 + half * 0.3, yb, 2.8, out=[half, 0, 0], guys=2)
        st.uplight(f'E{"L" if half < 0 else "R"}1', [x0 + half * 0.9, -4.0, 0.1], [x0, -4.0, 2.0])
        st.uplight(f'E{"L" if half < 0 else "R"}2', [x0 + half * 0.9, 4.0, 0.1], [x0, 4.0, 2.0])
    # the 8' tubes stand at the four ends of the tall walls
    for sx in (-1, 1):
        for sy in (-1, 1):
            st.tube('8Tube', [sx * (st.cx1 - 0.5), sy * (st.cy1 + m - 0.5), 0.1], [sx * (st.cx1 - 0.5), sy * (st.cy1 + m - 0.5), 2.5])
    st.dj_basics()
    st.beams_round_riser()
    st.floor_ring()
    st.floods_round([[-st.cx1, st.cy0 - m, 6], [st.cx1, st.cy0 - m, 6], [-st.cx1, st.cy1 + m, 6], [st.cx1, st.cy1 + m, 6]])
    st.projectors = [[0, -3.0, 2.6], [3.0, 0.0, 2.6], [-3.0, 0.0, 2.6]]
    st.proj_targets = [{'membranes': True}, {'membranes': 'left'}, {'membranes': 'right'}]
    st.checks += ['No scrim in this design: the walls are the screens. P1 throws at the wall behind the booth; the '
                  'short throws cover the left and right halves.',
                  'The tall walls are 30′ sails of spandex: they catch a lot of wind. They need a proper frame or a '
                  'rigger\'s sign-off.'] + STD_CHECKS
    return st


def grove():
    st = RoundStage('rd09_grove', 'R9 · Grove', BIG,
                    "A grove of 28 masts in two staggered rows rings the crowd, 14′ to 24′ tall, each flying a narrow white "
                    "spandex streamer down its length like a birch trunk. The eight moving heads stand on the tallest masts at "
                    "the front and back. The scrim stands at the back behind the trees as a moon. Looking out from the crowd you "
                    "see a forest of glowing trunks on every side.")
    ys = scrim_north(st, m=4.6)
    inner, outer = Path(st, 1.5, rc=2.0), Path(st, 3.2, rc=4.5)
    k = 0
    rng = [0.62, 0.15, 0.93, 0.4, 0.77, 0.08, 0.55, 0.31, 0.86, 0.2, 0.69, 0.47, 0.99, 0.12]
    ups = 0
    talls = []
    for row, (path, off) in enumerate(((inner, 0.0), (outer, 0.5))):
        for j in range(7):
            t = 0.5 + (j + 0.5 + off * 0.5) / 7.5 * 0.5
            p, n = path.at(t)
            if in_scrim_zone(ys, pad=0.6)(p) and row == 1:
                t = t + 0.03
                p, n = path.at(t)
            H = (14 + 10 * rng[(j + row * 7) % 14]) * FT
            for side in (1, -1):
                pp = p if side == 1 else mirror(p)
                nn = n if side == 1 else [-n[0], n[1], 0]
                tid = f'G{k + 1}'
                st.post(tid, pp[0], pp[1], H, out=nn, guys=3, spread=0.45)
                a = math.atan2(-pp[1], -pp[0])    # the streamer faces the DJ
                w = 0.7
                st.membrane(tid, lambda u, v, pp=pp, a=a, H=H: [pp[0] + math.cos(a) * 0.25 + (u - 0.5) * w * -math.sin(a) + 0.08 * math.sin(v * 9 + u * 3) * math.cos(a),
                                                                 pp[1] + math.sin(a) * 0.25 + (u - 0.5) * w * math.cos(a) + 0.08 * math.sin(v * 9 + u * 3) * math.sin(a),
                                                                 1.0 + v * (H - 1.3)], 'solid')
                if row == 0 and ups < 12 and j % 1 == 0 and j < 6:
                    st.uplight(tid, [pp[0] + math.cos(a) * 0.9, pp[1] + math.sin(a) * 0.9, 0.1] if False else
                               [pp[0] + nn[0] * 0.7, pp[1] + nn[1] * 0.7, 0.1], [pp[0], pp[1], H * 0.6])
                    ups += 1
                if side == 1 and row == 0:
                    talls.append((H, pp))
                k += 1
    # movers on four of the inner trees on the left, mirrored to the right
    picks = sorted(talls, key=lambda x: -x[0])[:4]
    st.beams_mirrored([[-abs(p[0]), p[1], H + 0.2] for H, p in picks])
    st.dj_basics()
    st.floor_ring()
    st.floods_round([[-st.cx1 - 2, st.cy0 - 2, 5], [st.cx1 + 2, st.cy0 - 2, 5], [-st.cx1 - 2, st.cy1 + 2, 5], [st.cx1 + 2, st.cy1 + 2, 5]], behind_scrim=ys)
    std_projectors(st, ys, sides='membranes')
    st.checks += ['Moving heads on mast tops: use a top plate and a safety, and check each mast takes the head\'s weight.',
                  'Each streamer is a spandex strip with a batten top and bottom, tied off to its mast.'] + STD_CHECKS
    return st


def nautilus():
    st = RoundStage('rd10_nautilus', 'R10 · Nautilus', BIG,
                    "One white spandex wall spirals round the crowd like a shell: it starts 5′ high at the front entrance, "
                    "winds all the way round, rising as it goes, and ends 30′ high behind the booth, overlapping its own start "
                    "so the way in is a curving passage between two walls. From inside, the room rises toward the back and "
                    "every wall is a screen.")
    turns = 1.08
    def spiral(s):
        """s in [0, 1] along the wall; returns (point, outward normal, height)."""
        m = 1.4 + 2.6 * s
        path = Path(st, m, rc=6.0)
        t = (s * turns - 0.04) % 1.0
        p, n = path.at(t)
        h = 1.5 + 7.6 * s ** 1.25
        return p, n, h
    segs = 6
    for i in range(segs):
        s0, s1 = i / segs, (i + 1) / segs
        def fn(u, v, s0=s0, s1=s1):
            p, n, h = spiral(s0 + (s1 - s0) * u)
            return [p[0], p[1], 0.3 + v * h]
        st.membrane(f'N{i + 1}', fn, 'solid')
        for j in range(4):
            s = s0 + (s1 - s0) * j / 3
            p, n, h = spiral(s)
            st.post(f'N{i + 1}.{j + 1}', p[0] + n[0] * 0.3, p[1] + n[1] * 0.3, h + 0.6, out=n, guys=3 if h > 5 else 2)
        for j in range(2):
            s = s0 + (s1 - s0) * (0.25 + 0.5 * j)
            p, n, h = spiral(s)
            st.uplight(f'N{i + 1}', [p[0] - n[0] * 0.0 + n[0] * 0.8, p[1] + n[1] * 0.8, 0.1], [p[0], p[1], 0.3 + h * 0.6])
    # the 8' tubes stand at the mouth of the spiral, two each side of the passage
    for s in (0.0, 0.05, 0.93, 0.99):
        p, n, h = spiral(s)
        st.tube('8Tube', [p[0] - n[0] * 0.4, p[1] - n[1] * 0.4, 0.1], [p[0] - n[0] * 0.4, p[1] - n[1] * 0.4, 2.5])
    st.dj_basics()
    st.beams_round_riser()
    st.floor_ring()
    st.floods_round([[-st.cx1, st.cy0 - 2, 4], [st.cx1, st.cy0 - 2, 4], [-st.cx1, st.cy1 + 3, 7], [st.cx1, st.cy1 + 3, 7]])
    st.projectors = [[0, -3.0, 2.6], [3.0, 0.0, 2.6], [-3.0, 0.0, 2.6]]
    st.proj_targets = [{'membranes': True}, {'membranes': 'left'}, {'membranes': 'right'}]
    st.checks += ['No scrim in this design: the spiral is the screen. P1 throws at the tall back of the spiral.',
                  'The tall end of the wall is 30′ of spandex: it needs a frame or a rigger\'s sign-off for wind.'] + STD_CHECKS
    return st


DESIGNS = [corolla, ripple, lanterns, fins, crown, arcade, light_box, canyon, grove, nautilus]


def main():
    data = json.load(open(STAGES))
    data['stages'] = [s for s in data['stages'] if s.get('group') != GROUP]
    bad = 0
    out = []
    for make in DESIGNS:
        st = make()
        errs = st.check()
        out.append(st.to_json())
        status = 'ok' if not errs else f'{len(errs)} problem(s)'
        print(f"{st.title:22s} posts {len(st.posts):2d}  sails {len(st.sails):2d}  walls {len(st.membranes):2d}  fixtures {len(st.fixtures):2d}  {status}")
        for e in errs:
            print('   -', e)
        bad += len(errs)
    data['stages'] += out
    if bad and '--force' not in sys.argv:
        print(f'{bad} problem(s): not written (use --force to write anyway)')
        return 1
    with open(STAGES, 'w') as f:
        json.dump(data, f, indent=1)
    print(f"wrote {len(out)} stages to {os.path.relpath(STAGES)}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
