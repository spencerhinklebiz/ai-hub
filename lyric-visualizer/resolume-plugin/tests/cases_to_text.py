"""shared/layout_cases.json -> one line per case for the C++ test (no JSON parser needed there)."""
import json, sys
from pathlib import Path
cases = json.loads((Path(__file__).resolve().parents[2] / "shared" / "layout_cases.json").read_text())
for c in cases:
    adv = c["advances"]
    pairs = ";".join(f"{k}={v}" for k, v in adv.items() if k != "default")
    lines = ";".join(",".join(str(i) for i in l) for l in c["expect"]["lines"])
    print("|".join([c["name"], c["layout"], str(c["box"]["w"]), str(c["box"]["h"]), str(c.get("scale", 1)),
                    ";".join(c["words"]), str(adv["default"]), pairs, repr(c["expect"]["size"]), lines]))
