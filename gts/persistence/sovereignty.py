"""Current solar-system claims from CCP's ESI Sovereignty Systems API."""

#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import random
from threading import Lock
import time
from urllib.request import Request, urlopen


ESI_BASE = "https://esi.evetech.net"
COMPATIBILITY_DATE = "2026-08-18"
MISSING_EXPIRES_RETRY_SECONDS = 30 * 60
EXPIRES_JITTER_MIN_SECONDS = 3 * 60
EXPIRES_JITTER_MAX_SECONDS = 5 * 60

_cache_lock = Lock()
_cached_claims: dict[int, SovereigntyClaim] | None = None
_claims_expires_at = 0.0
_cached_names: dict[int, str] | None = None
_names_key: tuple[int, ...] = ()
_names_expires_at = 0.0
_last_claims_error: str | None = None
_last_names_error: str | None = None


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
    """Fetch claims and holder names, caching each ESI response until Expires."""
    global _cached_claims, _claims_expires_at, _cached_names, _names_key, _names_expires_at
    global _last_claims_error, _last_names_error

    with _cache_lock:
        now = time.time()
        if _cached_claims is None or now >= _claims_expires_at:
            try:
                _cached_claims, _claims_expires_at = _fetch_claims(timeout)
                _last_claims_error = None
            except Exception as exc:
                _last_claims_error = str(exc)

        claims = (_cached_claims or {}).copy()
        holder_ids = tuple(sorted({claim.holder_id for claim in claims.values()
                                   if claim.holder_id is not None}))
        _last_names_error = None
        if holder_ids:
            names_need_refresh = (
                _cached_names is None or holder_ids != _names_key or now >= _names_expires_at
            )
            if names_need_refresh:
                try:
                    _cached_names, _names_expires_at = _fetch_names(holder_ids, timeout)
                    _names_key = holder_ids
                    _last_names_error = None
                except Exception as exc:
                    # Preserve last successful names while retrying this cache.
                    _last_names_error = str(exc)
        else:
            _last_names_error = None

        names = _cached_names or {}

        return {
            system_id: SovereigntyClaim(claim.kind, claim.holder_id,
                                        names.get(claim.holder_id))
            for system_id, claim in claims.items()
        }


def _fetch_claims(timeout: float) -> tuple[dict[int, SovereigntyClaim], float]:
    headers = _headers()
    request = Request(f"{ESI_BASE}/sovereignty/systems", headers=headers)
    with urlopen(request, timeout=timeout) as response:
        payload = json.load(response)
        expires_at = _epoch_expiry(response.headers.get("Expires"))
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
    fetched_at = time.time()
    cache_expiry = (expires_at + random.uniform(EXPIRES_JITTER_MIN_SECONDS,
                                                EXPIRES_JITTER_MAX_SECONDS)
                    if expires_at is not None else fetched_at + MISSING_EXPIRES_RETRY_SECONDS)
    return claims, cache_expiry


def _fetch_names(holder_ids: tuple[int, ...], timeout: float) -> tuple[dict[int, str], float]:
    request = Request(
        f"{ESI_BASE}/universe/names", data=json.dumps(list(holder_ids)).encode("utf-8"),
        headers={**_headers(), "Content-Type": "application/json"}, method="POST",
    )
    with urlopen(request, timeout=timeout) as response:
        rows = json.load(response)
        expires_at = _epoch_expiry(response.headers.get("Expires"))
    names = {row["id"]: row["name"] for row in rows
             if isinstance(row, dict) and type(row.get("id")) is int
             and isinstance(row.get("name"), str)}
    fetched_at = time.time()
    cache_expiry = (expires_at + random.uniform(EXPIRES_JITTER_MIN_SECONDS,
                                                EXPIRES_JITTER_MAX_SECONDS)
                    if expires_at is not None else fetched_at + MISSING_EXPIRES_RETRY_SECONDS)
    return names, cache_expiry


def _headers() -> dict[str, str]:
    return {"Accept": "application/json", "User-Agent": "SOG-System-Map/0.2",
            "X-Compatibility-Date": COMPATIBILITY_DATE}


def _epoch_expiry(value: str | None) -> float | None:
    if not value:
        return None
    try:
        expiry = parsedate_to_datetime(value)
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=timezone.utc)
        return expiry.timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def sovereignty_claims_cache_ttl() -> float | None:
    """Return seconds until the sovereignty response expires or its fallback retry."""
    with _cache_lock:
        now = time.time()
        if _cached_claims is None:
            return None
        return max(0.0, _claims_expires_at - now)


def holder_names_cache_ttl() -> float | None:
    """Return seconds until the name response expires or its fallback retry."""
    with _cache_lock:
        now = time.time()
        holder_ids = tuple(sorted({claim.holder_id for claim in (_cached_claims or {}).values()
                                   if claim.holder_id is not None}))
        if not holder_ids:
            return None
        if _cached_names is None or _names_key != holder_ids:
            return 0.0
        return max(0.0, _names_expires_at - now)


def sovereignty_fetch_errors() -> tuple[str | None, str | None]:
    """Return the latest claims and names fetch errors, if any."""
    with _cache_lock:
        return _last_claims_error, _last_names_error


def sovereignty_claims_expires_at() -> datetime | None:
    """Return the sovereignty response's ESI expiry time, if provided."""
    with _cache_lock:
        return (datetime.fromtimestamp(_claims_expires_at, timezone.utc)
                if _cached_claims is not None and _claims_expires_at > 0 else None)


def holder_names_expires_at() -> datetime | None:
    """Return the holder-name response's ESI expiry time, if provided."""
    with _cache_lock:
        holder_ids = tuple(sorted({claim.holder_id for claim in (_cached_claims or {}).values()
                                   if claim.holder_id is not None}))
        return (datetime.fromtimestamp(_names_expires_at, timezone.utc)
                if holder_ids and _cached_names is not None and _names_key == holder_ids
                and _names_expires_at > 0 else None)
