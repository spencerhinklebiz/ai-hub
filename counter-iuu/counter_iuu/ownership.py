"""Ownership investigation (the 'who controls them' layer) + the publish rule.

Enrichment clients are deliberately stubs: Equasis, IMO GISIS and corporate
registries require accounts and, in places, manual steps or paid access. Each
client exposes a clear `enrich()` interface and returns None (recording what it
needs) rather than inventing data. Wire real credentials/HTTP in where marked.

The important, non-optional logic here is `split_for_publication()`, which
enforces the rule that keeps the programme lawful and keeps people safe:

    * company / entity ownership  -> PUBLISHABLE  (corporate accountability)
    * named individuals, crew     -> RESTRICTED   (enforcement / labour only)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from .model import Vessel


class OwnershipClient(Protocol):
    name: str
    def enrich(self, vessel: Vessel) -> Optional[dict]: ...


@dataclass
class _StubClient:
    name: str
    needs: str

    def enrich(self, vessel: Vessel) -> Optional[dict]:
        # Not configured: record what resolving this vessel would require.
        vessel.provenance.setdefault("ownership_todo", f"{self.name}: {self.needs}")
        return None


def equasis_client() -> OwnershipClient:
    # https://www.equasis.org — free account; owner / ISM manager / operator.
    return _StubClient("Equasis", "free account + session login; look up by IMO")


def gisis_client() -> OwnershipClient:
    # https://gisis.imo.org — IMO company & registered-owner records.
    return _StubClient("IMO GISIS", "IMO public account; company/registered-owner by IMO number")


def opencorporates_client() -> OwnershipClient:
    # https://opencorporates.com — operating company -> parent -> UBO.
    return _StubClient("OpenCorporates", "API key or manual registry search per jurisdiction")


DEFAULT_CLIENTS: list[OwnershipClient] = [
    equasis_client(), gisis_client(), opencorporates_client(),
]


def enrich_ownership(vessels: list[Vessel], clients: list[OwnershipClient] | None = None) -> list[Vessel]:
    clients = clients if clients is not None else DEFAULT_CLIENTS
    for v in vessels:
        for c in clients:
            data = c.enrich(v)
            if not data:
                continue
            v.registered_owner = v.registered_owner or data.get("registered_owner")
            v.operator = v.operator or data.get("operator")
            v.manager = v.manager or data.get("manager")
            v.beneficial_owner = v.beneficial_owner or data.get("beneficial_owner")
            if data.get("source"):
                v.provenance[f"ownership:{c.name}"] = data["source"]
    return vessels


# ----------------------------------------------------------------------
# The publish-vs-protect split. This is the gate on every outbound product.
# ----------------------------------------------------------------------

PUBLIC_FIELDS = [
    "name", "imo", "mmsi", "flag", "status", "list_year", "listed_date",
    "source", "registered_owner", "operator", "manager", "beneficial_owner",
]

PUBLIC_WARNING = (
    "PUBLISHABLE — company/entity ownership only. Contains NO individual names "
    "or crew. Corporate-accountability layer."
)
RESTRICTED_WARNING = (
    "RESTRICTED — individual identities (named owners/masters/crew). "
    "Route only to RFMOs / flag states / INTERPOL NCBs / prosecutors / labour "
    "investigators. Do NOT publish. Crew are potential trafficking victims."
)


def split_for_publication(vessels: list[Vessel]) -> tuple[list[dict], list[dict]]:
    """Return (public_rows, restricted_rows).

    `public_rows` never contains an individual's name. `restricted_rows`
    carries the individuals, keyed back to the vessel so investigators can
    link them, and is the ONLY place person-level data appears.
    """
    public: list[dict] = []
    restricted: list[dict] = []
    for v in vessels:
        public.append({k: getattr(v, k) for k in PUBLIC_FIELDS})
        for p in v.individuals:
            restricted.append({
                "vessel_name": v.name,
                "vessel_imo": v.imo,
                "vessel_mmsi": v.mmsi,
                "person_name": p.name,
                "role": p.role,
                "nationality": p.nationality,
                "note": p.note,
            })
    return public, restricted
