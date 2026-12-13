#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from pathlib import Path
import json
from typing import Any, Iterable

from gts.models.static import Agent, Constellation, Corporation, Faction, Region, Ship, SolarSystem, StarGate, Station, StaticStore, set_active_static_store


_SDE_BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_OFFICIAL_SDE_DIR = _SDE_BASE_DIR / "eve-online-static-data-3772124-jsonl"
DEFAULT_ENHANCED_SDE_DIR = _SDE_BASE_DIR / "eve-online-static-data-3772124-jsonl"

_SDE_KEY_FIELDS = {
    "mapRegions.jsonl": "regionID",
    "mapConstellations.jsonl": "constellationID",
    "mapSolarSystems.jsonl": "solarSystemID",
    "mapStargates.jsonl": "stargateID",
    "mapPlanets.jsonl": "planetID",
    "mapMoons.jsonl": "moonID",
    "npcStations.jsonl": "stationID",
    "factions.jsonl": "factionID",
    "npcCorporations.jsonl": "corporationID",
    "npcCharacters.jsonl": "characterID",
    "stationOperations.jsonl": "operationID",
    "types.jsonl": "typeID",
}


def resolve_default_sde_dir() -> Path:
    """Return the current bundled SDE directory."""

    if DEFAULT_ENHANCED_SDE_DIR.exists():
        return DEFAULT_ENHANCED_SDE_DIR
    return DEFAULT_OFFICIAL_SDE_DIR


def _iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def _load_jsonl_map(base_dir: Path, filename: str) -> dict[int, dict[str, Any]]:
    path = base_dir / filename
    if not path.exists():
        return {}
    records: dict[int, dict[str, Any]] = {}
    for record in _iter_jsonl(path):
        key = record.get("_key")
        if not isinstance(key, int):
            key = record.get("id")
        if not isinstance(key, int):
            key = record.get(_SDE_KEY_FIELDS.get(filename, ""))
        if isinstance(key, int):
            records[key] = record
    return records


def _name_from(record: dict[str, Any], default: str = "") -> str:
    value = record.get("name", default)
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return str(value.get("en") or next((v for v in value.values() if isinstance(v, str) and v), default))
    return default


def _roman_numeral(value: Any) -> str:
    if not isinstance(value, int) or value < 1:
        return ""
    numerals = ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))
    result = []
    for number, symbol in numerals:
        count, value = divmod(value, number)
        result.append(symbol * count)
    return "".join(result)


def _planet_name(record: dict[str, Any], system_names: dict[int, str]) -> str:
    explicit_name = _name_from(record)
    if explicit_name:
        return explicit_name
    system_id = record.get("solarSystemID")
    system_name = system_names.get(system_id, "") if isinstance(system_id, int) else ""
    index = _roman_numeral(record.get("celestialIndex"))
    return f"{system_name} {index}".strip()


def _station_orbit_name(
    orbit_id: Any,
    system_names: dict[int, str],
    planets: dict[int, dict[str, Any]],
    moons: dict[int, dict[str, Any]],
) -> str:
    if not isinstance(orbit_id, int):
        return ""
    planet = planets.get(orbit_id)
    if planet is not None:
        return _planet_name(planet, system_names)
    moon = moons.get(orbit_id)
    if moon is None:
        return ""
    parent = planets.get(moon.get("orbitID"))
    parent_name = _planet_name(parent, system_names) if parent is not None else ""
    moon_index = moon.get("orbitIndex")
    if parent_name and isinstance(moon_index, int):
        return f"{parent_name} - Moon {moon_index}"
    return ""


def _derive_station_name(
    record: dict[str, Any],
    system_names: dict[int, str],
    planets: dict[int, dict[str, Any]],
    moons: dict[int, dict[str, Any]],
    corporations: dict[int, dict[str, Any]],
    operations: dict[int, dict[str, Any]],
) -> str:
    orbit_name = _station_orbit_name(record.get("orbitID"), system_names, planets, moons)
    owner_id = record.get("ownerID")
    corporation = _name_from(corporations.get(owner_id, {})) if isinstance(owner_id, int) else ""
    parts = [orbit_name, corporation]
    operation_id = record.get("operationID")
    operation = _name_from({"name": operations[operation_id].get("operationName")}) if isinstance(operation_id, int) and operation_id in operations else ""
    if record.get("useOperationName") is True and operation:
        parts.append(operation)
    return f"{parts[0]} - {' '.join(parts[1:])}" if orbit_name and corporation else ""


def _position3d(record: dict[str, Any]) -> tuple[float, float, float] | None:
    position = record.get("position")
    if isinstance(position, dict):
        x = position.get("x")
        y = position.get("y")
        z = position.get("z")
        if isinstance(x, (int, float)) and isinstance(y, (int, float)) and isinstance(z, (int, float)):
            return float(x), float(y), float(z)
    return None


def _attach_planets(system: SolarSystem, planets_by_system: dict[int, list[dict[str, Any]]]) -> None:
    system.planets = planets_by_system.get(system.id, [])


def _build_ship(record: dict[str, Any]) -> Ship | None:
    key = record.get("_key", record.get("id", record.get("typeID")))
    if not isinstance(key, int):
        return None
    name = _name_from(record)
    group = record.get("groupName") or record.get("group") or ""
    if not isinstance(group, str):
        group = str(group)
    can_dock = bool(record.get("canDock", record.get("dockable", False)))
    can_jump_drive = bool(record.get("canJumpDrive", record.get("jumpDriveCapable", False)))
    mass = record.get("mass")
    agility = record.get("agility")
    speed = record.get("speed")
    warp_speed = record.get("warpSpeed", record.get("baseWarpSpeed"))
    jump_distance = record.get("jumpDistance")
    fuel_consumption = record.get("fuelConsumption", record.get("jumpFuelConsumption"))
    jump_fatigue_multiplier = record.get("jumpFatigueMultiplier")
    navigation_type = record.get("navigationType", 0)
    jump_fuel_consumption_multiplier = record.get("jumpFuelConsumptionMultiplier")
    return Ship(
        id=key,
        name=name or str(key),
        group=group,
        can_dock=can_dock,
        can_jump_drive=can_jump_drive,
        mass=float(mass) if isinstance(mass, (int, float)) else 0.0,
        agility=float(agility) if isinstance(agility, (int, float)) else 0.0,
        speed=float(speed) if isinstance(speed, (int, float)) else 0.0,
        warp_speed=float(warp_speed) if isinstance(warp_speed, (int, float)) else 0.0,
        jump_distance=float(jump_distance) if isinstance(jump_distance, (int, float)) else 0.0,
        fuel_consumption=int(fuel_consumption) if isinstance(fuel_consumption, (int, float)) else 0,
        jump_fatigue_multiplier=float(jump_fatigue_multiplier) if isinstance(jump_fatigue_multiplier, (int, float)) else 0.0,
        navigation_type=int(navigation_type) if isinstance(navigation_type, int) else 0,
        jump_fuel_consumption_multiplier=float(jump_fuel_consumption_multiplier)
        if isinstance(jump_fuel_consumption_multiplier, (int, float))
        else None,
    )


def _build_station(record: dict[str, Any]) -> Station | None:
    key = record.get("_key", record.get("id", record.get("stationID")))
    system_id = record.get("solarSystemID", record.get("systemID"))
    if not isinstance(key, int) or not isinstance(system_id, int):
        return None
    name = _name_from(record, str(key))
    faction_id = record.get("factionID")
    return Station(id=key, name=name, system_id=system_id, faction_id=faction_id if isinstance(faction_id, int) else None)


def _build_agent(record: dict[str, Any]) -> Agent | None:
    key = record.get("_key", record.get("id", record.get("characterID")))
    if not isinstance(key, int):
        return None
    name = _name_from(record, str(key))
    system_id = record.get("solarSystemID", record.get("systemID"))
    station_id = record.get("stationID")
    corporation_id = record.get("corporationID", record.get("npcCorporationID"))
    return Agent(
        id=key,
        name=name,
        system_id=system_id if isinstance(system_id, int) else None,
        station_id=station_id if isinstance(station_id, int) else None,
        corporation_id=corporation_id if isinstance(corporation_id, int) else None,
    )


def load_static_store_from_sde(base_dir: Path | str | None = None) -> StaticStore:
    """Load the EVE SDE JSONL bundle into the Python static store.

    This builds the core universe graph:
    regions -> constellations -> solar systems -> stargates/stations/planets.
    It also fills the ship, faction, corporation, and agent indexes where the
    source files expose compatible identifiers.
    """

    sde_dir = Path(base_dir) if base_dir is not None else resolve_default_sde_dir()
    store = StaticStore()

    regions = _load_jsonl_map(sde_dir, "mapRegions.jsonl")
    constellations = _load_jsonl_map(sde_dir, "mapConstellations.jsonl")
    systems = _load_jsonl_map(sde_dir, "mapSolarSystems.jsonl")
    stargates = _load_jsonl_map(sde_dir, "mapStargates.jsonl")
    planets = _load_jsonl_map(sde_dir, "mapPlanets.jsonl")
    moons = _load_jsonl_map(sde_dir, "mapMoons.jsonl")
    stations = _load_jsonl_map(sde_dir, "npcStations.jsonl")
    factions = _load_jsonl_map(sde_dir, "factions.jsonl")
    corporations = _load_jsonl_map(sde_dir, "npcCorporations.jsonl")
    operations = _load_jsonl_map(sde_dir, "stationOperations.jsonl")
    agents = _load_jsonl_map(sde_dir, "npcCharacters.jsonl")
    types = _load_jsonl_map(sde_dir, "types.jsonl")

    store.faction_index = {
        key: Faction(id=key, name=_name_from(record, str(key)))
        for key, record in factions.items()
    }
    store.corporation_index = {
        key: Corporation(id=key, name=_name_from(record, str(key)))
        for key, record in corporations.items()
    }
    store.agent_index = {}

    system_planets: dict[int, list[dict[str, Any]]] = {}
    for record in planets.values():
        system_id = record.get("solarSystemID", record.get("systemID"))
        if not isinstance(system_id, int):
            continue
        system_planets.setdefault(system_id, []).append(record)

    store.regions = []
    region_objects: dict[int, Region] = {}
    for key, record in sorted(regions.items()):
        region = Region(id=key, name=_name_from(record, str(key)))
        region_objects[key] = region
        store.regions.append(region)

    constellation_objects: dict[int, Constellation] = {}
    for key, record in sorted(constellations.items()):
        region_id = record.get("regionID")
        constellation = Constellation(
            id=key,
            name=_name_from(record, str(key)),
            region_id=region_id if isinstance(region_id, int) else 0,
        )
        constellation_objects[key] = constellation
        if isinstance(region_id, int) and region_id in region_objects:
            region_objects[region_id].constellations.append(constellation)

    system_objects: dict[int, SolarSystem] = {}
    for key, record in sorted(systems.items()):
        constellation_id = record.get("constellationID")
        region_id = record.get("regionID")
        system = SolarSystem(
            id=key,
            name=_name_from(record, str(key)),
            region_id=region_id if isinstance(region_id, int) else 0,
            constellation_id=constellation_id if isinstance(constellation_id, int) else 0,
            security=record.get("securityStatus") if isinstance(record.get("securityStatus"), (int, float)) else None,
            security_class=record.get("securityClass", "") if isinstance(record.get("securityClass"), str) else "",
            faction_id=record.get("factionID") if isinstance(record.get("factionID"), int) else None,
            coordinates=_position3d(record),
            base_security=record.get("securityStatus") if isinstance(record.get("securityStatus"), (int, float)) else None,
        )
        system_objects[key] = system
        if isinstance(constellation_id, int) and constellation_id in constellation_objects:
            constellation_objects[constellation_id].systems.append(system)
            system.constellation = constellation_objects[constellation_id]
        if isinstance(region_id, int) and region_id in region_objects:
            system.region = region_objects[region_id]

    for system_id, planet_records in system_planets.items():
        system = system_objects.get(system_id)
        if system is None:
            continue
        system.planets = [
            {
                "id": record.get("_key", record.get("id")),
                "name": _name_from(record, ""),
                "type_id": record.get("typeID"),
                "position": _position3d(record),
                "raw": record,
            }
            for record in planet_records
        ]

    store.star_gates = []
    for key, record in sorted(stargates.items()):
        system_id = record.get("solarSystemID", record.get("systemID"))
        destination = record.get("destination")
        destination_id = record.get("destinationSystemID", record.get("destinationID"))
        if not isinstance(destination_id, int) and isinstance(destination, dict):
            destination_id = destination.get("solarSystemID")
        if not isinstance(system_id, int) or not isinstance(destination_id, int):
            continue
        gate = StarGate(
            id=key,
            name=_name_from(record, f"{system_id}->{destination_id}"),
            system_id=system_id,
            destination_system_id=destination_id,
            distance_ly=record.get("distance") if isinstance(record.get("distance"), (int, float)) else None,
        )
        store.star_gates.append(gate)
        if system_id in system_objects:
            system_objects[system_id].stargates.append(gate)

    system_names = {key: _name_from(record, str(key)) for key, record in systems.items()}
    for key, record in sorted(stations.items()):
        if not _name_from(record):
            record = dict(record)
            record["name"] = _derive_station_name(record, system_names, planets, moons, corporations, operations)
        station = _build_station(record)
        if station is None:
            continue
        store.stations_index[key] = station
        system = system_objects.get(station.system_id)
        if system is not None:
            system.stations.append(station)

    for key, record in sorted(agents.items()):
        agent = _build_agent(record)
        if agent is None:
            continue
        store.agent_index[key] = agent
        if agent.system_id is not None and agent.system_id in system_objects:
            system_objects[agent.system_id].agents.append(agent)

    ship_candidates = []
    for record in types.values():
        ship = _build_ship(record)
        if ship is not None:
            ship_candidates.append(ship)
    store.ship_index = {ship.id: ship for ship in ship_candidates}
    set_active_static_store(store)

    return store


def load_static_store_from_sde_jsonl(base_dir: Path | str | None = None) -> StaticStore:
    """Alias for `load_static_store_from_sde`."""

    return load_static_store_from_sde(base_dir)
