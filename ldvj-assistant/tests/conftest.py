import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ldvj.profile import load_profile  # noqa: E402


@pytest.fixture
def profile():
    return load_profile(ROOT / "profiles" / "default.yaml")


def run_live(y, sr, clock, director, arrival_delay=0.03):
    """Replay audio through the live path in simulated time, like the engine does."""
    from ldvj.analysis import LiveAnalyzer
    la = LiveAnalyzer(sr, clock)
    last = None
    acts, events = [], []
    for i in range(0, len(y), 512):
        t0 = i / sr
        now = t0 + 512 / sr + arrival_delay
        for e in la.feed(y[i:i + 512], t0):
            events.append((now, e))
            if e[0] == "section":
                acts += [(now, a) for a in director.on_section(e[1], e[2], clock.position_at(now), la.structure.state, now)]
            elif e[0] == "drop":
                acts += [(now, a) for a in director.on_drop_detected(e[1], la.structure.state, now)]
        b = math.floor(clock.beat_at(now))
        if last is None:
            last = b
        for bb in range(last + 1, b + 1):
            acts += [(now, a) for a in director.on_beat(clock.position(bb), la.structure.state, now)]
        last = max(last, b)
    return la, acts, events
