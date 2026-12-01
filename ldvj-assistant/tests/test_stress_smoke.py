"""A short DJ set through the live path, as a guard against regressions (≈15 s)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "stress"))

import set_sim  # noqa: E402


def test_a_short_set_holds_up():
    rep, events, truth = set_sim.run(minutes=4.5, sr=44100, verbose=False)
    assert rep["errors"] == 0
    assert rep["grid_ms_p95_settled"] is not None and rep["grid_ms_p95_settled"] < 30
    assert rep["section_accuracy"] >= 0.8
    assert rep["drops_on_beat"] >= rep["drops_true"] - 1
    assert rep["mem_peak_mb"] < 50
