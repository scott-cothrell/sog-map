#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from math import ceil, sqrt
from typing import Any

LIGHT_YEAR_IN_METERS = 9_460_000_000_000_000.0
DEFAULT_JUMP_HOP_TIME = 15.0


def _attr(obj: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if obj is None:
            break
        value = getattr(obj, name, default)
        if value is not default:
            return value
    return default


def get_distance_ly(system_a: Any, system_b: Any) -> float:
    """Return the straight-line distance in light-years between two systems."""

    a_coords = _attr(system_a, "coordinates", "coords", default=None)
    b_coords = _attr(system_b, "coordinates", "coords", default=None)
    if not a_coords or not b_coords:
        return 0.0
    ax, ay, az = a_coords
    bx, by, bz = b_coords
    dx = float(ax) - float(bx)
    dy = float(ay) - float(by)
    dz = float(az) - float(bz)
    return sqrt(dx * dx + dy * dy + dz * dz) / LIGHT_YEAR_IN_METERS


def get_jump_range(ship: Any, pilot: Any = None) -> float:
    """Return the effective jump-drive range in light-years."""

    base_range = _attr(ship, "jump_distance", "jumpDistance", default=0.0) or 0.0
    if base_range <= 0.0:
        return 0.0
    jdc = int(_attr(pilot, "jdc", "JDC", default=0) or 0)
    return float(base_range) * (1.0 + 0.2 * jdc)


def get_base_fuel(ship: Any, pilot: Any = None) -> float:
    """Return the per-light-year fuel baseline for the ship."""

    fuel_consumption = float(_attr(ship, "fuel_consumption", "fuelConsumption", default=0) or 0)
    if fuel_consumption <= 0:
        return 0.0
    jfc = int(_attr(pilot, "jfc", "JFC", default=0) or 0)
    jf = int(_attr(pilot, "jf", "JF", default=0) or 0)
    fuel = fuel_consumption * (1.0 - 0.1 * jfc)
    fuel_multiplier = _attr(ship, "jump_fuel_consumption_multiplier", "jumpFuelConsumptionMultiplier", default=None)
    if fuel_multiplier is not None:
        fuel *= float(fuel_multiplier)
    if _attr(ship, "group", default="").find("Freighter") != -1:
        fuel *= 1.0 - 0.1 * jf
    return max(fuel, 0.0)


def get_fuel(distance_ly: float, ship: Any, pilot: Any = None) -> int:
    """Return the estimated isotope cost for a jump."""

    if distance_ly <= 0.0:
        return 0
    return int(ceil(get_base_fuel(ship, pilot) * float(distance_ly)))


def get_estimated_fatigue(previous_fatigue: float, distance_ly: float, ship: Any) -> tuple[float, float]:
    """Return the updated cooldown and fatigue estimates after one jump."""

    multiplier = float(_attr(ship, "jump_fatigue_multiplier", "jumpFatigueMultiplier", default=0.0) or 0.0)
    jump_scale = 1.0 + float(distance_ly) * multiplier
    cooldown = max(previous_fatigue, jump_scale)
    fatigue = min(30.0, max(previous_fatigue, 1.0) * jump_scale)
    return fatigue, cooldown


def get_hop_time_seconds(distance_ly: float) -> float:
    """Return a simple jump-hop duration used for route scoring."""

    if distance_ly <= 0.0:
        return DEFAULT_JUMP_HOP_TIME
    return DEFAULT_JUMP_HOP_TIME + distance_ly * 0.0
