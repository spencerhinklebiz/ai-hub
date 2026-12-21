"""Normalized vessel model + identity resolution and de-duplication.

The whole point of the identity layer is that the same hull shows up under
different names, flags and MMSIs across lists. We normalize, pick the most
stable key we have (IMO > MMSI > name+flag), and merge records that refer to
the same vessel while tracking where each field came from (provenance).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from typing import Any, Optional


_WS = re.compile(r"\s+")
_NONALNUM = re.compile(r"[^A-Z0-9 ]+")


def normalize_name(name: Optional[str]) -> str:
    """Upper-case, strip punctuation, collapse whitespace.

    'Fu Lien No.1' -> 'FU LIEN NO 1'   so it matches 'FU LIEN NO. 1' etc.
    """
    if not name:
        return ""
    s = name.upper()
    s = _NONALNUM.sub(" ", s)
    s = _WS.sub(" ", s).strip()
    return s


def normalize_imo(imo: Optional[str]) -> Optional[str]:
    """IMO numbers are 7 digits. Return the digits or None (never guess)."""
    if not imo:
        return None
    digits = re.sub(r"\D", "", str(imo))
    return digits if len(digits) == 7 else None


@dataclass
class Person:
    """An individual associated with a vessel. RESTRICTED — never published.

    Captains/masters, named individual owners, and crew live here. Crew in IUU
    fisheries are overwhelmingly potential trafficking victims; this data is
    routed only to enforcement / labour investigators.
    """
    name: str
    role: str = ""            # master | owner-individual | crew | other
    nationality: str = ""
    note: str = ""


@dataclass
class Vessel:
    name: str
    imo: Optional[str] = None
    mmsi: Optional[str] = None
    call_sign: Optional[str] = None
    flag: Optional[str] = None
    flag_note: str = ""

    # --- ownership (company / entity level == publishable) ---
    registered_owner: Optional[str] = None
    operator: Optional[str] = None
    manager: Optional[str] = None
    beneficial_owner: Optional[str] = None  # ultimate controlling ENTITY

    # --- listing metadata ---
    source: str = ""
    list_year: Optional[int] = None
    listed_date: Optional[str] = None
    status: str = "listed"
    wcpfc_ref: Optional[str] = None
    maintain_next_year: Optional[bool] = None

    # --- RESTRICTED (individuals) — never enters a public report ---
    individuals: list[Person] = field(default_factory=list)

    notes: str = ""

    # --- behavioural scoring (Layer C), populated by scoring.py ---
    risk_score: int = 0
    flags: list[str] = field(default_factory=list)

    provenance: dict[str, str] = field(default_factory=dict)

    # ------------------------------------------------------------------
    def identity_key(self) -> str:
        """Most stable key available. Prefer IMO, then MMSI, then name+flag."""
        imo = normalize_imo(self.imo)
        if imo:
            return f"IMO:{imo}"
        if self.mmsi:
            return f"MMSI:{self.mmsi}"
        return f"NAMEFLAG:{normalize_name(self.name)}|{(self.flag or '?').upper()}"

    def to_row(self) -> dict[str, Any]:
        """Flat dict for CSV/JSON. Individuals are excluded here on purpose."""
        d = asdict(self)
        d.pop("individuals", None)
        d.pop("provenance", None)
        d["flags"] = ";".join(self.flags)
        return d


def _prefer(a: Any, b: Any) -> Any:
    """Keep a non-empty value; fall back to the other."""
    if a in (None, "", []):
        return b
    return a


def merge(a: Vessel, b: Vessel) -> Vessel:
    """Merge two records believed to be the same vessel.

    Fields already set on `a` win; `b` fills the blanks. Notes are combined and
    provenance is unioned so you can always trace where a value came from.
    """
    for f in (
        "imo", "mmsi", "call_sign", "flag", "flag_note",
        "registered_owner", "operator", "manager", "beneficial_owner",
        "list_year", "listed_date", "wcpfc_ref", "maintain_next_year",
    ):
        setattr(a, f, _prefer(getattr(a, f), getattr(b, f)))

    if b.source and b.source not in a.source:
        a.source = f"{a.source}+{b.source}" if a.source else b.source

    notes = [n for n in (a.notes, b.notes) if n]
    a.notes = " | ".join(dict.fromkeys(notes))

    # individuals: union by (name, role)
    seen = {(p.name, p.role) for p in a.individuals}
    for p in b.individuals:
        if (p.name, p.role) not in seen:
            a.individuals.append(p)

    a.provenance = {**b.provenance, **a.provenance}
    return a


def dedupe(vessels: list[Vessel]) -> list[Vessel]:
    """Collapse records with the same identity_key into one merged record."""
    out: dict[str, Vessel] = {}
    for v in vessels:
        k = v.identity_key()
        out[k] = merge(out[k], v) if k in out else v
    return list(out.values())
