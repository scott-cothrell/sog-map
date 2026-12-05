"""Current solar-system claims from CCP's ESI Sovereignty Systems API."""

from __future__ import annotations

from dataclasses import dataclass
import json
from urllib.request import Request, urlopen


ESI_BASE = "https://esi.evetech.net"
COMPATIBILITY_DATE = "2026-08-18"


@dataclass(frozen=True, slots=True)
class SovereigntyClaim:
    kind: str
    holder_id: int | None = None
    holder_name: str | None = None

    def display(self) -> str:
        if self.kind == "unclaimed":
            return "Unclaimed"
        return f"{self.kind.title()}: {self.holder_name or f'ID {self.holder_id}'}"


def fetch_sovereignty(timeout: float = 8.0) -> dict[int, SovereigntyClaim]:
    headers = {"Accept": "application/json", "User-Agent": "SOG-System-Map/0.1",
               "X-Compatibility-Date": COMPATIBILITY_DATE}
    request = Request(f"{ESI_BASE}/sovereignty/systems", headers=headers)
    with urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
    if not isinstance(payload, dict) or not isinstance(payload.get("solar_systems"), list):
        raise ValueError("ESI returned an unexpected sovereignty response")

    claims: dict[int, SovereigntyClaim] = {}
    for row in payload["solar_systems"]:
        if not isinstance(row, dict) or type(row.get("solar_system_id")) is not int:
            continue
        claim = row.get("claim")
        if not isinstance(claim, dict):
            continue
        for kind, key in (("alliance", "alliance_id"), ("faction", "faction_id")):
            holder = claim.get(kind)
            if isinstance(holder, dict) and type(holder.get(key)) is int:
                claims[row["solar_system_id"]] = SovereigntyClaim(kind, holder[key])
                break
        else:
            if claim.get("unclaimed") is True:
                claims[row["solar_system_id"]] = SovereigntyClaim("unclaimed")

    holder_ids = sorted({claim.holder_id for claim in claims.values() if claim.holder_id is not None})
    if holder_ids:
        try:
            names_request = Request(
                f"{ESI_BASE}/universe/names", data=json.dumps(holder_ids).encode("utf-8"),
                headers={**headers, "Content-Type": "application/json"}, method="POST",
            )
            with urlopen(names_request, timeout=timeout) as response:
                names = {row["id"]: row["name"] for row in json.load(response)
                         if isinstance(row, dict) and type(row.get("id")) is int
                         and isinstance(row.get("name"), str)}
            claims = {system_id: SovereigntyClaim(claim.kind, claim.holder_id,
                                                   names.get(claim.holder_id))
                      for system_id, claim in claims.items()}
        except Exception:
            pass  # IDs still identify holders when name resolution is unavailable.
    return claims
