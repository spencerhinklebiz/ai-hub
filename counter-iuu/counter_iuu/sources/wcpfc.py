"""WCPFC IUU vessel list source.

WCPFC publishes its IUU list through Commission / TCC documents and a listing
page at meetings.wcpfc.int. There is no clean public JSON API, so the robust
approach is:

  1. Keep a local export (CSV or JSON) of the official list, and
  2. Load + normalize it here.

`load()` reads the bundled seed JSON (a minimal, honest bootstrap). Once you
have the official list, use `from_csv()` to ingest authoritative fields.

Official list:  https://meetings.wcpfc.int/  (search "IUU Vessel List")
Combined list:  https://www.iuu-vessels.org/
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from ..model import Vessel

DATA = Path(__file__).resolve().parents[2] / "data" / "wcpfc_iuu_2026.json"


class WCPFCSource:
    name = "WCPFC"

    def __init__(self, path: Path = DATA):
        self.path = Path(path)

    def load(self) -> list[Vessel]:
        raw = json.loads(self.path.read_text())
        src = raw.get("source", "WCPFC")
        year = raw.get("list_year")
        eff = raw.get("effective_date")
        prov = raw.get("provenance", {})
        vessels: list[Vessel] = []
        for v in raw.get("vessels", []):
            vessels.append(
                Vessel(
                    name=v["name"],
                    imo=v.get("imo"),
                    mmsi=v.get("mmsi"),
                    flag=v.get("flag"),
                    flag_note=v.get("flag_note", ""),
                    source=src,
                    list_year=v.get("listed_year", year),
                    listed_date=eff,
                    status=v.get("status", "listed"),
                    wcpfc_ref=v.get("wcpfc_ref"),
                    maintain_next_year=v.get("maintain_2027_recommended"),
                    notes=v.get("notes", ""),
                    provenance=prov,
                )
            )
        return vessels

    @classmethod
    def from_csv(cls, csv_path: str | Path) -> list[Vessel]:
        """Ingest an official WCPFC export.

        Expected (case-insensitive) headers, all optional except name:
            name, imo, mmsi, call_sign, flag, registered_owner, operator,
            manager, beneficial_owner, list_year, listed_date, status, notes
        """
        rows: list[Vessel] = []
        with open(csv_path, newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            reader.fieldnames = [(h or "").strip().lower() for h in reader.fieldnames or []]
            for r in reader:
                g = lambda k: (r.get(k) or "").strip() or None
                if not g("name"):
                    continue
                rows.append(
                    Vessel(
                        name=g("name"),
                        imo=g("imo"),
                        mmsi=g("mmsi"),
                        call_sign=g("call_sign"),
                        flag=g("flag"),
                        registered_owner=g("registered_owner"),
                        operator=g("operator"),
                        manager=g("manager"),
                        beneficial_owner=g("beneficial_owner"),
                        source="WCPFC",
                        list_year=int(g("list_year")) if g("list_year") else None,
                        listed_date=g("listed_date"),
                        status=g("status") or "listed",
                        notes=g("notes") or "",
                        provenance={"all": f"WCPFC CSV export: {Path(csv_path).name}"},
                    )
                )
        return rows
