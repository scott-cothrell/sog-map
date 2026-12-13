#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

ACTIVE_STATIC_STORE: StaticStore | None = None


@dataclass(slots=True)
class Region:
    """Top-level universe region containing constellations."""

    id: int
    name: str
    constellations: list[Constellation] = field(default_factory=list)


@dataclass(slots=True)
class Constellation:
    """Regional subdivision containing solar systems."""

    id: int
    name: str
    region_id: int
    systems: list[SolarSystem] = field(default_factory=list)


@dataclass(slots=True)
class SolarSystem:
    """Static solar-system record used as the routing graph node."""

    id: int
    name: str
    region_id: int
    constellation_id: int
    security: float | None = None
    security_class: str = ""
    faction_id: int | None = None
    coordinates: tuple[float, float, float] | None = None
    features: int = 0
    stargates: list[StarGate] = field(default_factory=list)
    planets: list[Any] = field(default_factory=list)
    stations: list[Station] = field(default_factory=list)
    agents: list[Agent] = field(default_factory=list)
    num_ice_anoms: int = 0
    voro_sections: list[Any] = field(default_factory=list)
    base_security: float | None = None
    invasion_status: str = ""
    constellation: Constellation | None = None
    region: Region | None = None


@dataclass(slots=True)
class StarGate:
    """Static stargate link between two solar systems."""

    id: int
    name: str
    system_id: int
    destination_system_id: int
    distance_ly: float | None = None


@dataclass(slots=True)
class Station:
    """Station record tied to a solar system."""

    id: int
    name: str
    system_id: int
    faction_id: int | None = None


@dataclass(slots=True)
class Ship:
    """Ship type metadata used by route planning and planner presets."""

    id: int
    name: str
    group: str = ""
    can_dock: bool = False
    can_jump_drive: bool = False
    mass: float = 0.0
    agility: float = 0.0
    speed: float = 0.0
    warp_speed: float = 0.0
    jump_distance: float = 0.0
    fuel_consumption: int = 0
    jump_fatigue_multiplier: float = 0.0
    navigation_type: int = 0
    jump_fuel_consumption_multiplier: float | None = None


@dataclass(slots=True)
class Faction:
    """Faction lookup entry used for systems and standings."""

    id: int
    name: str


@dataclass(slots=True)
class Corporation:
    """Corporation lookup entry used for agents and structures."""

    id: int
    name: str


@dataclass(slots=True)
class Agent:
    """NPC agent record attached to a system, station, or corporation."""

    id: int
    name: str
    system_id: int | None = None
    station_id: int | None = None
    corporation_id: int | None = None


@dataclass(slots=True)
class StaticStore:
    """Static universe dataset loaded from `static.pbuf`."""

    regions: list[Region] = field(default_factory=list)
    star_gates: list[StarGate] = field(default_factory=list)
    faction_index: dict[int, Faction] = field(default_factory=dict)
    corporation_index: dict[int, Corporation] = field(default_factory=dict)
    agent_index: dict[int, Agent] = field(default_factory=dict)
    ship_index: dict[int, Ship] = field(default_factory=dict)
    systems_index: dict[int, SolarSystem] = field(default_factory=dict)
    constellations_index: dict[int, Constellation] = field(default_factory=dict)
    stations_index: dict[int, Station] = field(default_factory=dict)


def set_active_static_store(store: StaticStore | None) -> None:
    """Register the currently loaded static universe store."""

    global ACTIVE_STATIC_STORE
    ACTIVE_STATIC_STORE = store


def get_active_static_store() -> StaticStore | None:
    """Return the currently registered static universe store, if any."""

    return ACTIVE_STATIC_STORE
