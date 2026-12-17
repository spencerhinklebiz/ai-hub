"""Orchestration: load -> normalize -> dedupe -> enrich -> split -> emit.

Runs end-to-end on the blacklist + ownership layers with no network and no
token. If GFW_API_TOKEN is set it also resolves vessels and pulls recent
events (Layers B + C). Outputs land in build/.
"""
from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from .gfw import GFWClient, GFWNotConfigured
from .model import Vessel, dedupe
from .ownership import enrich_ownership, split_for_publication, PUBLIC_WARNING, RESTRICTED_WARNING
from .sources.wcpfc import WCPFCSource

BUILD = Path(__file__).resolve().parents[1] / "build"


def _write_csv(path: Path, rows: list[dict], banner: Optional[str] = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        if banner:
            fh.write(f"# {banner}\n")
        if not rows:
            fh.write("# (no rows)\n")
            return
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def run(region: str = "WCPFC", with_gfw: bool = True, days: int = 90) -> dict[str, Any]:
    # Layer A — blacklist
    vessels: list[Vessel] = WCPFCSource().load()
    vessels = dedupe(vessels)

    # Ownership — company-level enrichment (stubs until credentials wired)
    vessels = enrich_ownership(vessels)

    # Layers B + C — GFW (only if a token is present)
    gfw = GFWClient()
    gfw_status = "disabled (no GFW_API_TOKEN)"
    gfw_hits = 0
    if with_gfw and gfw.enabled:
        end = date.today()
        start = end - timedelta(days=days)
        datasets = [
            "public-global-fishing-events:latest",
            "public-global-port-visits-events:latest",
            "public-global-encounters-events:latest",
        ]
        try:
            for v in vessels:
                match = gfw.resolve_vessel(v)
                if not match:
                    continue
                gfw_hits += 1
                vid = match.get("id") or match.get("vesselId")
                v.provenance["gfw"] = f"resolved id={vid}"
                evts = gfw.events(vid, datasets, start.isoformat(), end.isoformat())
                v.notes = (v.notes + f" | GFW events({days}d): {len(evts)}").strip(" |")
            gfw_status = f"enabled — {gfw_hits}/{len(vessels)} resolved"
        except GFWNotConfigured as e:
            gfw_status = f"disabled ({e})"
        except Exception as e:  # network/endpoint drift — keep the run alive
            gfw_status = f"error: {e.__class__.__name__}: {e}"

    # Emit full normalized table
    full_rows = [v.to_row() for v in vessels]
    _write_csv(BUILD / f"{region.lower()}_vessels.csv", full_rows)
    (BUILD / f"{region.lower()}_vessels.json").write_text(
        json.dumps(full_rows, indent=2, ensure_ascii=False)
    )

    # Split into publishable vs restricted
    public, restricted = split_for_publication(vessels)
    _write_csv(BUILD / "public_network_report.csv", public, banner=PUBLIC_WARNING)
    _write_csv(BUILD / "restricted_annex.csv", restricted, banner=RESTRICTED_WARNING)

    summary = {
        "region": region,
        "vessels": len(vessels),
        "publishable_rows": len(public),
        "restricted_rows": len(restricted),
        "gfw": gfw_status,
        "outputs": sorted(str(p.relative_to(BUILD.parent)) for p in BUILD.glob("*")),
    }
    (BUILD / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary
