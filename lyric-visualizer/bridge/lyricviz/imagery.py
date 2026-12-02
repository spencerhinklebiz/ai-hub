"""Imagery from a room full of conversations (sandbox).

Each listening device is a conversation ("source"). We pull imagery out of what each one says, then
balance the conversations so one loud table doesn't own the screen:
  blend      a little of every conversation in each image
  spotlight  each image focuses on the next conversation in turn, the others in the background
  shared     what several conversations are talking about wins
The balance setting goes from 0 (the conversation that talks most gets most of the image) to 1 (every
active conversation gets an equal share).

Pure Python, no I/O: the bridge's Imaginer feeds it and turns the result into an image prompt.
"""
from __future__ import annotations

import math
import re
import time
from collections import deque
from dataclasses import dataclass, field

# --------------------------------------------------------------------------- lexicon
# word -> visual motif. Kinds weight how much a word pulls the picture.
_THINGS = """
ocean:rolling ocean waves|sea:open sea|wave:cresting waves|river:winding river|lake:still lake|rain:falling rain|storm:storm clouds|
cloud:towering clouds|sky:vast sky|sun:blazing sun|moon:pale moon|star:scattered stars|galaxy:spiral galaxy|planet:floating planet|
space:deep space|mountain:distant mountains|forest:dense forest|tree:lone tree|flower:blooming flowers|rose:rose petals|garden:overgrown garden|
desert:endless desert dunes|snow:drifting snow|ice:cracked ice|fire:roaring fire|flame:flickering flames|smoke:curling smoke|
volcano:erupting volcano|island:small island|beach:empty beach|wind:sweeping wind|thunder:lightning strikes|lightning:forked lightning|
city:city skyline|street:empty street|building:towering buildings|bridge:long bridge|tower:tall tower|road:open road|car:speeding cars|
train:passing train|plane:jet contrails|boat:small boat|ship:ship on the horizon|house:glowing house|home:warm lit window|door:open door|
window:lit window|room:empty room|wall:crumbling wall|garden:wild garden|machine:intricate machinery|robot:chrome automaton|
computer:circuit patterns|phone:glowing screens|screen:glowing screens|music:sound waves|song:sound waves|dance:swirling dancers|
party:confetti and lights|light:shafts of light|bird:flock of birds|fish:school of fish|horse:running horses|wolf:lone wolf|cat:sleek cat silhouette|
dog:loyal dog silhouette|butterfly:butterfly wings|whale:whale breaching|snake:coiling serpent|dragon:winged dragon|heart:glowing heart|
eye:giant eye|hand:open hands|face:abstract face|mirror:shattered mirror|clock:clock faces|book:open book pages|paper:floating paper|
map:old map|key:golden key|coin:scattered coins|gold:gold leaf|diamond:faceted diamond|crystal:crystal formations|glass:glass shards|
bottle:glass bottle|wine:red wine swirl|coffee:steam rising from coffee|food:still life of food|bread:loaves of bread|fruit:ripe fruit|
apple:red apple|baby:newborn glow|child:paper kites|school:chalkboard diagrams|church:stained glass|temple:ancient temple|castle:castle ruins|
ruin:overgrown ruins|road:winding road|path:forest path|stairs:endless staircase|ladder:ladder into the clouds|wheel:turning wheel|
rocket:rocket launch|satellite:orbiting satellite|ghost:translucent figure|angel:feathered wings|wing:feathered wings|feather:drifting feathers|
crown:golden crown|sword:gleaming blade|ring:interlocking rings|thread:tangled threads|rope:knotted rope|net:woven net|web:spider web|
seed:sprouting seeds|root:tangled roots|leaf:falling leaves|grass:windswept grass|field:golden field|farm:rolling farmland|
cave:glowing cave|tunnel:light at the end of a tunnel|maze:labyrinth|tide:rising tide|harbor:harbor lights|mountain:mountain peaks|
balloon:floating balloons|kite:kites in the wind|candle:candlelight|lamp:lamplight|neon:neon signs|sign:flickering signs|
"""
_IDEAS = """
time:hourglass sand dissolving|future:horizon of chrome and light|past:faded photographs|memory:fragments of old photographs|
dream:surreal floating islands|dreams:surreal floating islands|idea:sparks of light|ideas:sparks of light|mind:labyrinth of thoughts|
money:gold leaf and coins|work:gears and clockwork|job:gears and clockwork|deadline:hourglass running out|business:glass towers|
freedom:birds bursting into open sky|free:birds bursting into open sky|love:intertwined forms|relationship:two intertwined threads|
family:tree with deep roots|friend:two lanterns side by side|friendship:two lanterns side by side|together:hands joining|
connection:glowing network of threads|change:metamorphosis, chrysalis|growth:sprouting roots|grow:sprouting roots|
death:wilting flowers|life:blooming life|birth:dawn breaking|beginning:first light of dawn|end:sunset fading|
journey:long winding road|travel:passport stamps and maps|adventure:mountain expedition|home:warm lit window|
war:smoke and ash|peace:white doves|power:lightning and steel|politics:chess pieces|game:chess pieces|chaos:fractured shapes|
truth:clear crystal|lie:masks|secret:locked box|mystery:fog and lanterns|question:spiral staircase|answer:door of light|
choice:forking paths|decision:forking paths|risk:tightrope|fear:shadows reaching|hope:light through clouds|
faith:cathedral light|god:radiant light|spirit:ethereal glow|soul:ethereal glow|universe:cosmic web|energy:crackling energy|
technology:circuit landscapes|ai:neural network of light|internet:web of light|data:streams of data|science:atoms and orbits|
art:paint splashes|story:open book pages|history:ancient ruins|news:paper storm|world:spinning globe|nature:wild nature|
health:green sprouts|body:human silhouette|sleep:moonlit clouds|night:starry night|morning:sunrise|weekend:sunlit picnic|
summer:golden haze|winter:frost patterns|spring:cherry blossoms|autumn:falling leaves|celebration:fireworks|wedding:petals and lace|
birthday:candles and balloons|holiday:string lights|vacation:palm shadows|sport:motion blur athletes|football:stadium lights|
"""
_LIGHT = "dark:deep shadows|darkness:deep shadows|bright:brilliant light|glow:soft glow|shine:shimmering light|shadow:long shadows|" \
         "sunset:sunset glow|sunrise:sunrise glow|dawn:dawn light|dusk:dusk haze|fog:thick fog|mist:drifting mist|haze:hazy light|" \
         "sparkle:sparkles|spark:sparks|flash:flash of light|electric:electric arcs|"
_TEXTURE = "velvet:velvet folds|silk:flowing silk|metal:brushed metal|steel:polished steel|chrome:liquid chrome|rust:rust texture|" \
           "stone:carved stone|marble:veined marble|wood:wood grain|sand:rippled sand|dust:floating dust|water:liquid surface|" \
           "liquid:liquid forms|soft:soft focus|sharp:sharp shards|broken:broken fragments|shattered:shattered fragments|smooth:smooth gradients|"
_MOTION = "fly:soaring|flying:soaring|fall:falling|falling:falling|run:rushing motion|running:rushing motion|spin:spinning|" \
          "spinning:spinning|float:floating|floating:floating|explode:explosion|burst:bursting|flow:flowing|melt:melting|" \
          "melting:melting|grow:growing|rise:rising|rising:rising|sink:sinking|drift:drifting|swirl:swirling|crash:collision|"
_COLORS = {
    "red": "#d7263d", "crimson": "#a4161a", "orange": "#f46036", "amber": "#ffb000", "gold": "#e6b422", "golden": "#e6b422",
    "yellow": "#ffd23f", "green": "#2e933c", "emerald": "#1b998b", "teal": "#0e9aa7", "turquoise": "#3dccc7", "blue": "#1f4e9c",
    "navy": "#14213d", "cyan": "#00c2d1", "purple": "#6a2c91", "violet": "#7b2cbf", "magenta": "#d81e5b", "pink": "#ff70a6",
    "white": "#f2f2f2", "black": "#0b0b0f", "grey": "#7d7d85", "gray": "#7d7d85", "silver": "#c0c5ce", "brown": "#7a4e2d",
    "indigo": "#3a0ca3", "rose": "#e0607e", "neon": "#39ff14", "ivory": "#fffff0", "copper": "#b87333", "scarlet": "#ff2400",
}
# feeling -> (mood words for the prompt, palette)
_FEELINGS = {
    "happy": ("joyful, warm golden light", ["gold", "orange", "pink"]), "joy": ("joyful, warm golden light", ["gold", "orange", "pink"]),
    "excited": ("electric, vibrant energy", ["magenta", "cyan", "yellow"]), "fun": ("playful, bright", ["pink", "yellow", "cyan"]),
    "love": ("tender, romantic glow", ["rose", "crimson", "gold"]), "sad": ("melancholy, muted rain-washed tones", ["navy", "grey", "silver"]),
    "lonely": ("solitary, vast empty space", ["navy", "grey", "white"]), "angry": ("furious, jagged red energy", ["red", "black", "orange"]),
    "anger": ("furious, jagged red energy", ["red", "black", "orange"]), "afraid": ("ominous, creeping shadows", ["black", "indigo", "grey"]),
    "scared": ("ominous, creeping shadows", ["black", "indigo", "grey"]), "anxious": ("restless, flickering tension", ["teal", "grey", "amber"]),
    "stress": ("restless, flickering tension", ["teal", "grey", "amber"]), "stressed": ("restless, flickering tension", ["teal", "grey", "amber"]),
    "calm": ("serene, still and spacious", ["teal", "blue", "white"]), "peaceful": ("serene, still and spacious", ["teal", "blue", "white"]),
    "tired": ("hazy, slow dusk", ["indigo", "rose", "grey"]), "proud": ("triumphant, radiant", ["gold", "crimson", "white"]),
    "hope": ("hopeful, light breaking through", ["gold", "cyan", "white"]), "beautiful": ("dreamlike, luminous", ["rose", "gold", "violet"]),
    "crazy": ("chaotic, kaleidoscopic", ["magenta", "neon", "cyan"]), "weird": ("uncanny, surreal", ["violet", "teal", "amber"]),
    "amazing": ("awe-struck, cosmic", ["violet", "cyan", "gold"]), "wonderful": ("awe-struck, luminous", ["gold", "violet", "cyan"]),
    "nostalgic": ("nostalgic, faded film", ["amber", "brown", "rose"]), "miss": ("longing, faded film", ["amber", "rose", "grey"]),
    "wild": ("untamed, explosive", ["orange", "magenta", "green"]), "chill": ("relaxed, cool haze", ["teal", "violet", "blue"]),
}
_KIND_WEIGHT = {"idea": 1.0, "thing": 1.0, "light": 0.9, "color": 0.8, "feeling": 0.8, "texture": 0.7, "motion": 0.6, "word": 0.15}

STOP = set("""a about above after again against all almost also am an and any are aren't around as at be because been before
being below between both but by can can't cannot could couldn't did didn't do does doesn't doing don't down during each even
ever every few for from further get gets getting got gonna gotta had hadn't has hasn't have haven't having he he'd he'll he's her
here here's hers herself him himself his how how's i i'd i'll i'm i've if in into is isn't it it's its itself just kind know
let's like literally maybe me mean more most much must my myself no nor not now of off oh ok okay on once only or other ought our
ours ourselves out over own pretty probably really right said same say says see she she'd she'll she's should shouldn't so some
something such sure than that that's the their theirs them themselves then there there's these they they'd they'll they're
they've thing things think this those though thought through to too totally um uh under until up us very want wanna was wasn't way
we we'd we'll we're we've well went were weren't what what's when when's where where's which while who who's whom why why's will
with won't would wouldn't yeah yes yet you you'd you'll you're you've your yours yourself yourselves actually anyway basically
going go goes come comes came make makes made take takes took tell told look looks looking stuff lot lots good great nice bad
yeah yep nope hey hi hello thanks thank please sorry guess bit little big new old one two three first last next back still
already always never sometimes today tomorrow yesterday tonight time's people person guy guys man woman nothing
everything anything someone somebody everyone anybody forever whatever whenever because cause though although honestly
seriously definitely exactly probably anyways other another being doing having saying talking talked laughed laughing
wanted needed tried trying called asked remember remembered happened happen everybody minute minutes hours second
seconds week weeks month months year years""".split())


def _parse(spec: str, kind: str, out: dict):
    for item in spec.replace("\n", "").split("|"):
        if ":" in item:
            w, m = item.split(":", 1)
            out.setdefault(w.strip(), (kind, m.strip()))


LEXICON: dict[str, tuple[str, str]] = {}
_parse(_IDEAS, "idea", LEXICON)
_parse(_THINGS, "thing", LEXICON)
_parse(_LIGHT, "light", LEXICON)
_parse(_TEXTURE, "texture", LEXICON)
_parse(_MOTION, "motion", LEXICON)
for _c in _COLORS:
    LEXICON.setdefault(_c, ("color", _c))
for _f, (_mood, _pal) in _FEELINGS.items():
    LEXICON.setdefault(_f, ("feeling", _mood))

WORD_RE = re.compile(r"[a-z][a-z']*")


def lookup(word: str):
    """(lemma, kind, motif) for a word, trying simple English endings; None if it isn't imagery."""
    w = word.lower().strip("'")
    cands = [w]
    if w.endswith("ies") and len(w) > 4:
        cands.append(w[:-3] + "y")
    if w.endswith("es") and len(w) > 4:
        cands.append(w[:-2])
    if w.endswith("s") and len(w) > 3:
        cands.append(w[:-1])
    if w.endswith("ing") and len(w) > 5:
        cands += [w[:-3], w[:-3] + "e", w[:-4]]
    if w.endswith("ed") and len(w) > 4:
        cands += [w[:-2], w[:-1], w[:-3]]
    for c in cands:
        if c in LEXICON:
            k, m = LEXICON[c]
            return c, k, m
    return None


def content_words(text: str):
    """Every word that might carry imagery: (lemma, kind, motif). Unknown nouns-ish words come back as kind 'word'."""
    out = []
    for w in WORD_RE.findall(text.lower()):
        if w in STOP:
            continue
        hit = lookup(w)
        if hit:
            out.append(hit)
        elif len(w) >= 5 and "'" not in w and not w.endswith(("ed", "ing", "ly")):
            out.append((w, "word", w))  # maybe a noun we don't know; only used when a conversation has no imagery
    return out


# --------------------------------------------------------------------------- the room
@dataclass
class Heard:
    text: str
    t: float
    words: list


@dataclass
class Conversation:
    source: str
    lines: deque = field(default_factory=lambda: deque(maxlen=400))
    last_t: float = 0.0

    def recent_text(self, now: float, window: float = 75.0, max_chars: int = 1500) -> list[str]:
        out, n = [], 0
        for h in reversed(self.lines):
            if now - h.t > window or n + len(h.text) > max_chars:
                break
            out.append(h.text)
            n += len(h.text)
        return out[::-1]


class Room:
    def __init__(self, half_life: float = 30.0, active_for: float = 90.0, keep_for: float = 300.0):
        self.half_life = half_life
        self.active_for = active_for
        self.keep_for = keep_for
        self.convs: dict[str, Conversation] = {}
        self.turn = 0  # spotlight rotation

    def hear(self, source: str, text: str, t: float | None = None):
        source = (str(source).strip() or "Room")[:40]
        text = " ".join(str(text).split())[:600]
        if not text:
            return
        t = time.time() if t is None else t
        c = self.convs.setdefault(source, Conversation(source))
        c.lines.append(Heard(text, t, content_words(text)))
        c.last_t = max(c.last_t, t)

    def forget(self):
        self.convs.clear()

    def prune(self, now: float):
        for k in [k for k, c in self.convs.items() if now - c.last_t > self.keep_for]:
            del self.convs[k]
        for c in self.convs.values():
            while c.lines and now - c.lines[0].t > self.keep_for:
                c.lines.popleft()

    def active(self, now: float) -> list[Conversation]:
        return sorted((c for c in self.convs.values() if now - c.last_t <= self.active_for), key=lambda c: c.source)

    def terms(self, conv: Conversation, now: float) -> dict[str, dict]:
        """lemma -> {score, kind, motif}: imagery weight with recent words counting most."""
        out: dict[str, dict] = {}
        decay = math.log(2) / self.half_life
        for h in conv.lines:
            age = now - h.t
            if age > self.keep_for:
                continue
            r = math.exp(-decay * max(0.0, age))
            for lemma, kind, motif in h.words:
                e = out.setdefault(lemma, {"score": 0.0, "kind": kind, "motif": motif})
                e["score"] += _KIND_WEIGHT[kind] * r
        return out

    def activity(self, conv: Conversation, now: float) -> float:
        decay = math.log(2) / self.half_life
        return sum(len(h.text.split()) * math.exp(-decay * max(0.0, now - h.t)) for h in conv.lines)

    # ------------------------------------------------------------------ balancing
    def compose(self, now: float | None = None, mode: str = "blend", balance: float = 0.8, max_motifs: int = 7,
                advance: bool = True) -> dict:
        """Balance the active conversations into one picture: motifs, mood, palette and who got what share."""
        now = time.time() if now is None else now
        self.prune(now)
        convs = self.active(now)
        if not convs:
            return {"motifs": [], "mood": "", "palette": [], "words": [], "conversations": [], "focus": None, "mode": mode}
        balance = min(1.0, max(0.0, float(balance)))
        acts = [self.activity(c, now) for c in convs]
        raw = [max(a, 1e-6) ** (1 - balance) for a in acts]  # balance 1 -> everyone equal; 0 -> by how much they talk
        shares = [r / sum(raw) for r in raw]
        per = []
        for c, sh in zip(convs, shares):
            ts = self.terms(c, now)
            total = sum(e["score"] for e in ts.values()) or 1.0
            per.append({lemma: {**e, "n": e["score"] / total * sh} for lemma, e in ts.items()})
        # how many conversations mention each lemma (shared themes)
        reach: dict[str, int] = {}
        for ts in per:
            for lemma in ts:
                reach[lemma] = reach.get(lemma, 0) + 1
        focus = None
        if mode == "spotlight":
            focus = self.turn % len(convs)
            if advance:
                self.turn += 1

        def pick_from(ts: dict, k: int, taken: set):
            ranked = sorted(ts.items(), key=lambda kv: -kv[1]["n"])
            got = [lemma for lemma, e in ranked if lemma not in taken and e["kind"] not in ("feeling", "color", "word")][:k]
            if not got:  # no imagery words at all: fall back to the words this conversation keeps coming back to
                got = [lemma for lemma, e in ranked if lemma not in taken and e["kind"] == "word" and e["score"] >= 0.25][:min(k, 2)]
            taken.update(got)
            return got

        chosen: list[tuple[str, int]] = []  # (lemma, conversation index)
        taken: set = set()
        if mode == "shared":
            combined: dict[str, float] = {}
            for ts in per:
                for lemma, e in ts.items():
                    combined[lemma] = combined.get(lemma, 0.0) + e["n"]
            for lemma in combined:
                combined[lemma] *= 1 + 0.8 * (reach[lemma] - 1)
            merged = {lemma: {"n": v, "kind": next(ts[lemma]["kind"] for ts in per if lemma in ts),
                              "score": max(ts[lemma]["score"] for ts in per if lemma in ts)} for lemma, v in combined.items()}
            for lemma in pick_from(merged, max_motifs, taken):
                chosen.append((lemma, max(range(len(per)), key=lambda i: per[i].get(lemma, {}).get("n", 0))))
        else:
            if mode == "spotlight":
                quota = [1] * len(convs)
                quota[focus] = max(1, max_motifs - (len(convs) - 1))
            else:  # blend: share of the motifs follows each conversation's share, at least one each
                quota = [max(1, round(sh * max_motifs)) for sh in shares]
            order = sorted(range(len(convs)), key=lambda i: -(2 if i == focus else shares[i]))
            for i in order:
                for lemma in pick_from(per[i], quota[i], taken):
                    chosen.append((lemma, i))
            chosen = chosen[:max(max_motifs, len(convs))]

        def motif_of(lemma, i):
            return per[i][lemma]["motif"]

        motifs = [{"lemma": lemma, "motif": motif_of(lemma, i), "source": convs[i].source,
                   "kind": per[i][lemma]["kind"], "shared": reach[lemma] > 1} for lemma, i in chosen]
        # mood and palette across the room, weighted by share
        feel: dict[str, float] = {}
        cols: dict[str, float] = {}
        for ts in per:
            for lemma, e in ts.items():
                if e["kind"] == "feeling":
                    feel[lemma] = feel.get(lemma, 0) + e["n"]
                elif e["kind"] == "color":
                    cols[lemma] = cols.get(lemma, 0) + e["n"]
        mood, palette = "", []
        if feel:
            top = max(feel, key=feel.get)
            mood, palette = _FEELINGS[top][0], list(_FEELINGS[top][1])
        named = sorted(cols, key=cols.get, reverse=True)[:3]
        palette = (named + [p for p in palette if p not in named])[:4]
        words = [m["lemma"] for m in motifs if m["kind"] != "word"][:3]
        return {
            "motifs": motifs, "mood": mood, "palette": palette, "words": words, "mode": mode,
            "focus": convs[focus].source if focus is not None else None,
            "conversations": [{"source": c.source, "share": round(sh, 3), "activity": round(a, 2),
                               "last": round(now - c.last_t, 1),
                               "top": [lemma for lemma, _ in sorted(ts.items(), key=lambda kv: -kv[1]["n"])
                                       if ts[lemma]["kind"] != "word"][:6]}
                              for c, sh, a, ts in zip(convs, shares, acts, per)],
        }


# --------------------------------------------------------------------------- prompts
STYLES = {
    "abstract": "abstract fluid art, flowing organic shapes, rich color fields, painterly texture",
    "dreamscape": "surreal dreamscape, soft volumetric light, floating forms, cinematic depth",
    "cosmic": "cosmic nebula, glowing particles, deep space, iridescent light",
    "ink": "ink and watercolor bleeding on wet paper, loose brush strokes, negative space",
    "glitch": "glitch art, datamosh, chromatic aberration, scan lines, digital decay",
    "geometric": "minimal geometric abstraction, bold shapes, clean gradients, bauhaus balance",
    "photo": "cinematic photograph, shallow depth of field, moody lighting, film grain",
}
NEGATIVE = "text, letters, words, watermark, logo, signature, faces of real people, frame, border"


def build_prompt(comp: dict, style: str = "abstract") -> str:
    parts = [m["motif"] for m in comp.get("motifs", [])]
    if comp.get("mood"):
        parts.append(comp["mood"] + " atmosphere")
    if comp.get("palette"):
        parts.append("palette of " + ", ".join(comp["palette"]))
    parts.append(STYLES.get(style, style or STYLES["abstract"]))
    parts.append("no text")
    return ", ".join(p for p in parts if p)


def palette_hex(names) -> list[str]:
    return [_COLORS[n] for n in names if n in _COLORS]
