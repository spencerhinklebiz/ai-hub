import copy
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from isv_surround.config import DEFAULT_LAYOUT, validate_layout
from isv_surround.renderer import Renderer
from isv_surround.rig import compute_alignment, lf_map

WEB = Path(__file__).resolve().parents[1] / "isv_surround" / "web"


def test_tower_delays_put_surrounds_behind_the_mains():
    lay = validate_layout(DEFAULT_LAYOUT)
    al = compute_alignment(lay)
    c = lay["speed_of_sound"]
    # rear left: distance from the mains' centre (0, 6, 2.5) to (-4.5, -6.5, 2.5)
    d = np.hypot(4.5, 12.5)
    assert al["rearL"]["delay_ms"] == pytest.approx(d / c * 1000 + lay["precedence_ms"], abs=0.01)
    assert al["mainL"]["delay_ms"] == 0
    assert al["subs"]["delay_ms"] >= 0
    # far speaker (ridge) at ~41 m: >100 ms
    assert al["far"]["delay_ms"] > 100
    for s in lay["speakers"]:
        if s["role"] == "ring":  # a listener next to any surround still hears the mains first
            direct_from_mains = np.linalg.norm(np.array(s["pos"]) - np.array([0, 6, 2.5])) / c * 1000
            assert al[s["id"]]["delay_ms"] >= direct_from_mains + 9.99


def test_lf_map_flags_split_subs():
    lay = validate_layout(DEFAULT_LAYOUT)
    together = lf_map(lay, 63, 0.5, include_mains=False)[3]
    split = copy.deepcopy(lay)
    split["speakers"] = [s for s in split["speakers"] if s["role"] != "sub"] + [
        {"id": "subL", "name": "Sub L", "role": "sub", "out": 3, "pos": [-5, 6, 0.3]},
        {"id": "subR", "name": "Sub R", "role": "sub", "out": 9, "pos": [5, 6, 0.3]}]
    split = validate_layout(split)
    apart = lf_map(split, 63, 0.5, include_mains=False)[3]
    assert together["warning"] == ""
    assert apart["dead_zone_pct"] > together["dead_zone_pct"]
    assert apart["warning"]


def test_renderer_gains():
    r = Renderer(validate_layout(DEFAULT_LAYOUT))
    g = r.gains(*r.xy[2], 0.0)
    assert np.isclose(np.sum(g * g), 1.0)
    assert int(np.argmax(g)) == 2
    wide = r.gains(*r.xy[2], 1.0)
    assert np.max(wide) / np.min(wide) < np.max(g) / np.min(g)


def test_default_layout_json_matches_python():
    on_disk = json.loads((WEB / "default_layout.json").read_text())
    assert on_disk == validate_layout(DEFAULT_LAYOUT), "run tools/export_default_layout.py"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_page_rig_math_matches_python():
    lay = validate_layout(DEFAULT_LAYOUT)
    alt = copy.deepcopy(lay)
    alt["align_mode"] = "reference"
    alt["speakers"][3]["delay_trim_ms"] = 2.5
    alt["speakers"][4]["gain_trim_db"] = -1.5
    for layout in (lay, alt):
        js = (f"const R=require({json.dumps(str(WEB / 'rig.js'))});"
              f"console.log(JSON.stringify(R.computeAlignment({json.dumps(layout)})))")
        out = json.loads(subprocess.check_output(["node", "-e", js]))
        py = compute_alignment(layout)
        for k in py:
            assert out[k]["delay_ms"] == pytest.approx(py[k]["delay_ms"], abs=0.002)
            assert out[k]["gain_db"] == pytest.approx(py[k]["gain_db"], abs=0.02)
