"""Client for EvE-Scout's public Thera and Turnur signatures feed."""

#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from dataclasses import dataclass
import json
from urllib.request import Request, urlopen


SIGNATURES_URL = "https://api.eve-scout.com/v2/public/signatures"


@dataclass(frozen=True, slots=True)
class HubConnection:
    hub: str
    destination_id: int
    destination_name: str
    hub_signature: str = ""
    signature: str = ""
    wormhole_type: str = ""
    expires_at: str = ""


def fetch_hub_connections(timeout: float = 5.0) -> list[HubConnection]:
    """Fetch currently completed Thera/Turnur exits from EvE-Scout."""
    request = Request(
        SIGNATURES_URL,
        headers={"Accept": "application/json", "User-Agent": "SOG-System-Map/0.2"},
    )
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if isinstance(payload, dict):
        payload = payload.get("data", payload.get("signatures", payload.get("results", [])))
    if not isinstance(payload, list):
        raise ValueError("EvE-Scout returned an unexpected signatures response")

    connections: list[HubConnection] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        if row.get("completed") is not True or row.get("signature_type") != "wormhole":
            continue
        # EvE-Scout's "out" endpoint is the hub system; "in" is the exit.
        hub = str(row.get("out_system_name") or row.get("hub") or "").strip()
        destination_id = row.get("in_system_id")
        destination_name = row.get("in_system_name") or ""
        if hub.casefold() not in {"thera", "turnur"} or not isinstance(destination_id, int):
            continue
        connections.append(
            HubConnection(
                hub=hub.title(),
                destination_id=destination_id,
                destination_name=str(destination_name),
                hub_signature=str(row.get("out_signature") or ""),
                signature=str(row.get("in_signature") or ""),
                wormhole_type=str(row.get("wh_type") or ""),
                expires_at=str(row.get("expires_at") or ""),
            )
        )
    return connections
