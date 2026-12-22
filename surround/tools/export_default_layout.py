"""Regenerates isv_surround/web/default_layout.json from config.DEFAULT_LAYOUT
(the page uses it when no engine is running). Run after changing the default."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from isv_surround.config import DEFAULT_LAYOUT, validate_layout  # noqa: E402

out = Path(__file__).resolve().parents[1] / "isv_surround" / "web" / "default_layout.json"
out.write_text(json.dumps(validate_layout(DEFAULT_LAYOUT), indent=2) + "\n")
print(f"wrote {out}")
