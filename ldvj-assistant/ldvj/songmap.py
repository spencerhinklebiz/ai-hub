"""Where are we in the song, and when is the next change coming?

Dance music is built in blocks: sections run 8, 16 or 32 bars, and a track runs a few
minutes with one to three drops. The song map follows the sections as the analysis calls
them and keeps, for the song that's playing:

  bars into the song and into the current section
  how far through the song we probably are (from how long songs have run so far)
  when the current section will probably end, and how sure that is
  which drop of the song this is

The lengths it expects start from what dance tracks usually do and are replaced by what
it has actually heard: section lengths and song lengths it has seen (this set, and every
set before it, kept in the taste file) count for more and more.
"""
from __future__ import annotations

from dataclasses import dataclass, field

BLOCKS = (4, 8, 16, 32, 64)

# how often a section of each kind runs each length, before anything has been heard
PRIOR = {
    "intro":     {8: 2, 16: 4, 32: 3, 64: 1},
    "groove":    {8: 2, 16: 5, 32: 4, 64: 1},
    "breakdown": {8: 3, 16: 5, 32: 2},
    "build":     {4: 1, 8: 5, 16: 3},
    "drop":      {8: 2, 16: 5, 32: 3},
    "end":       {8: 3, 16: 4, 32: 2},
}
SONG_BARS_PRIOR = 96          # a track as a DJ plays it: ~3 minutes at 128 before the next blends in


@dataclass
class SongPlace:
    song: int = 0
    bar_in_song: int = 0
    section: str = "waiting"
    bar_in_section: int = 0
    expected_section_bars: int = 16
    bars_to_change: int | None = None      # to the most likely end of this section
    change_conf: float = 0.0               # how likely the section ends right there
    progress: float = 0.0                  # 0..1 through the song (estimate)
    expected_song_bars: int = SONG_BARS_PRIOR
    drops_in_song: int = 0

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class SongMap:
    lengths: dict = field(default_factory=dict)    # section -> {bars: weight} heard so far
    song_lengths: list = field(default_factory=list)
    place: SongPlace = field(default_factory=SongPlace)
    _sec_start: int = 0
    _song_start: int | None = None
    _song: int = -1

    # ---------------------------------------------------------------- learning
    def _heard_section(self, section: str, bars: int) -> None:
        if section not in PRIOR or bars < 2:
            return
        snapped = min(BLOCKS, key=lambda b: abs(b - bars))
        if abs(snapped - bars) > max(2, snapped // 4):
            return                              # cut short by a mix or a misread: not a length
        d = self.lengths.setdefault(section, {})
        d[snapped] = d.get(snapped, 0.0) + 1.0

    def _heard_song(self, bars: int) -> None:
        if bars >= 24:
            self.song_lengths.append(bars)
            del self.song_lengths[:-50]

    # ---------------------------------------------------------------- following
    def on_bar(self, bar: int, section: str, song: int, song_active: bool) -> SongPlace:
        p = self.place
        if not song_active:
            if self._song_start is not None:
                self._heard_song(bar - self._song_start)
            self._song_start = None
            p.section, p.bar_in_section, p.bars_to_change, p.change_conf = section, 0, None, 0.0
            return p
        if song != self._song or self._song_start is None:
            if self._song_start is not None:
                self._heard_song(bar - self._song_start)     # blended into the next one
            self._song, self._song_start, self._sec_start = song, bar, bar
            p.drops_in_song = 0
            p.section = section
        if section != p.section:
            self._heard_section(p.section, bar - self._sec_start)
            if section == "drop":
                p.drops_in_song += 1
            self._sec_start = bar
        p.song, p.section = song, section
        p.bar_in_song = bar - self._song_start
        p.bar_in_section = bar - self._sec_start
        p.expected_song_bars = self.expected_song_bars()
        p.progress = min(1.0, p.bar_in_song / max(p.expected_song_bars, 1))
        nxt = self.next_change(section, p.bar_in_section)
        p.bars_to_change, p.change_conf, p.expected_section_bars = nxt
        return p

    def expected_song_bars(self) -> int:
        heard = sorted(self.song_lengths)
        if not heard:
            return SONG_BARS_PRIOR
        med = heard[len(heard) // 2]
        w = len(heard) / (len(heard) + 3)
        return int(round(w * med + (1 - w) * SONG_BARS_PRIOR))

    def length_odds(self, section: str) -> dict[int, float]:
        """How often this kind of section runs each length: what dance music does, then what we've heard."""
        prior = PRIOR.get(section, {16: 1})
        heard = self.lengths.get(section, {})
        n = sum(heard.values())
        tot_p = sum(prior.values())
        out = {}
        for b in sorted(set(prior) | set(heard)):
            out[b] = (prior.get(b, 0) / tot_p) * 4 + heard.get(b, 0)   # the prior counts as 4 sections
        tot = sum(out.values()) or 1.0
        return {b: v / tot for b, v in out.items()} if n or prior else {16: 1.0}

    def next_change(self, section: str, bar_in_section: int) -> tuple[int | None, float, int]:
        """(bars until the most likely end, how likely it ends there, that length) given it's
        lasted this long already."""
        odds = {b: v for b, v in self.length_odds(section).items() if b > bar_in_section}
        if not odds:
            # longer than anything we expected: the next 8-bar block is as good a guess as any
            nb = (bar_in_section // 8 + 1) * 8
            return nb - bar_in_section, 0.3, nb
        tot = sum(odds.values())
        best = max(odds, key=lambda b: (odds[b], -b))
        first = min(odds)
        # the nearest possible end, if it's likely enough, is the one to get ready for
        pick = first if odds[first] / tot >= 0.35 else best
        return pick - bar_in_section, odds[pick] / tot, pick

    # ---------------------------------------------------------------- keeping
    def to_json(self) -> dict:
        return {"lengths": {k: {str(b): w for b, w in v.items()} for k, v in self.lengths.items()},
                "song_lengths": self.song_lengths[-50:]}

    def load_json(self, d: dict) -> None:
        self.lengths = {k: {int(b): float(w) for b, w in v.items()} for k, v in (d.get("lengths") or {}).items()}
        self.song_lengths = [int(x) for x in d.get("song_lengths") or []]
