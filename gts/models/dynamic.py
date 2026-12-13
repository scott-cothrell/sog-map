#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Flag, auto
from typing import Any

from gts.models.static import SolarSystem

ACTIVE_DYNAMIC_STORE: DynamicStore | None = None


class RouteOption(Flag):
    """Bitflags that control route search behavior.

    These options tell the router which space types to avoid or prefer, whether
    to use jump mechanics, and whether to optimize for safety, time, or effort.
    """

    NONE = 0
    AVOID_NULL_SEC = 0x1
    AVOID_LOW_SEC = 0x2
    AVOID_HIGH_SEC = 0x4
    AVOID_INCURSIONS = 0x8
    AVOID_NPC_NULLSEC = 0x10
    PREFER_SAFER = 0x20
    WAYPOINT_OPTIMIZED = 0x40
    TIME_OPTIMIZED = 0x80
    ALT_GRAPH = 0x100
    PREFER_ALT_GRAPH = 0x200
    USE_BRIDGES = 0x400
    USE_WORMHOLES = 0x800
    USE_GATES = 0x1000
    USE_JUMP_DRIVE = 0x2000
    AVOID_TRIGLAV_SYSTEMS = 0x4000
    AVOID_EDENCOM_SYSTEMS = 0x8000
    USE_BEACONS = 0x100000
    USE_STATIONS = 0x200000
    UNSAFE_STATIONS = 0x400000
    EFFORT_OPTIMIZED = 0x800000
    PREVENT_FATIGUED_JUMPS = 0x1000000
    ASSUME_COVERT_T3 = 0x2000000
    MULTI_DESTINATION = 0x40000000


class JumpType(Flag):
    """Bitflags that classify the kind of traversal step in a route.

    The router uses these values to describe how each hop was taken and to
    apply the appropriate cost, fatigue, or restriction rules.
    """

    NONE = 0x1
    CYNO = 0x2
    GATE = 0x4
    BRIDGE = 0x8
    BEACON = 0x10
    STATION = 0x20
    WORMHOLE = 0x40
    ALT = 0x100
    OFFICE = 0x200
    BEACON_VISUAL = 0x400
    FATIGUE = 0x800
    COOLDOWN = 0x1000
    COVERT = 0x2000
    PORTAL = 0x4000
    WAYPOINT = 0x8000
    WAIT = 0x10000
    CITADEL = 0x20000
    NON_JUMP_DRIVE = 0x4C
    JUMP_DRIVE = 0x4032
    IGNORED = 0xFFFF00


@dataclass(slots=True)
class EdgeWeights:
    """Routing cost preset used by the hybrid and jump routers.

    Lower values make an edge type more attractive to the router. Higher values
    push the router toward alternatives when they exist.

    Field intent, based on the recovered C# app:
    - GateBridge / GateDefault: gate traversal cost
    - JumpBeacon / JumpBridge / JumpDefault / JumpHigh / JumpStation /
      JumpStationBeacon / JumpChar / JumpCitadel: jump traversal costs by edge
      type
    - PodWeight / PodThreshold and KillWeight / KillThreshold: kill/pod
      penalties that begin once the relevant threshold is exceeded
    - StandingNeut / StandingBad / StandingTerrible: standing-based penalties
    - Wormhole: wormhole traversal cost
    """

    name: str = "Default"
    gate_bridge: int = 4
    gate_default: int = 5
    pod_weight: float = 8.0
    pod_threshold: int = 10
    kill_weight: float = 5.0
    kill_threshold: int = 10
    jump_beacon: int = 6
    jump_bridge: int = 20
    jump_default: int = 8
    jump_high: int = 200
    jump_station: int = 7
    jump_station_beacon: int = 6
    jump_char: int = 7
    standing_neut: int = 20
    standing_bad: int = 40
    standing_terrible: int = 60
    wormhole: int = 10
    jump_citadel: int = 4


@dataclass(slots=True)
class Pilot:
    """Pilot skill bundle used when estimating jump capability.

    Fields map the user's jump-related skills and the pilot name used by saved
    route configurations.
    """

    name: str
    jdc: int = 0
    jfc: int = 0
    jf: int = 0

    def skills(self) -> str:
        return f"{self.jdc}/{self.jfc}/{self.jf}"


@dataclass(slots=True)
class JumpBridge:
    """Player-authored jump bridge link between two systems.

    `from_system_id` and `to_system_id` identify the endpoints, while the
    remaining fields describe the bridge's status, display metadata, and source.
    """

    from_system_id: int = 0
    to_system_id: int = 0
    online: bool = True
    base: Any = None
    destination: Any = None
    bridge_line: int = 0
    corporation: str = ""
    friendly: bool = False
    source: int = 0


@dataclass(slots=True)
class JumpBridgePos:
    """Planet/moon location for a jump bridge endpoint."""

    planet: int = 0
    moon: int = 0


@dataclass(slots=True)
class CynoBeacon:
    """Beacon metadata for a system-level cyno destination."""

    system_id: int = -1
    note: str = ""


@dataclass(slots=True)
class Standing:
    """Standing/contact entry used by route penalties and prioritization."""

    contact_id: int = 0
    contact_name: str = ""
    value: float = 0.0
    prio_index: int = 0


@dataclass(slots=True)
class Wormhole:
    """Live wormhole record used by the route planner.

    The fields track decay and mass state, the two linked systems/anomalies,
    the signature, timestamps, and where the wormhole record came from.
    """

    decay_state: int = 0
    mass_state: int = 0
    from_anomaly: str = ""
    to_anomaly: str = ""
    sig: str = ""
    lastseen: Any = None
    expiry_deadline: Any = None
    source: int = 0


@dataclass(slots=True)
class Citadel:
    """Structure record used as a possible jump destination or service node.

    The fields capture the owning corporation, structure type, offered services,
    display name, provenance, notes, and optional structure ID.
    """

    system: Any = None
    corporation: str = ""
    type: str = ""
    services: set[str] = field(default_factory=set)
    name: str = ""
    data_source: int = 0
    comment: str = ""
    structure_id: int | None = None


@dataclass(slots=True)
class Waypoint:
    """Single waypoint in a multi-stop route.

    `system` is the destination system, `forced_jump_type` constrains how the
    hop is taken, and `wait_time` inserts a delay before continuing.
    """

    system: Any = None
    forced_jump_type: JumpType = JumpType.NONE
    wait_time: int = 0


@dataclass(slots=True)
class RouteParameters:
    """Inputs that control route generation and scoring.

    The fields capture route options, maximum fatigue, avoidance lists,
    waypoints, alternate destinations, ship and pilot context, starting state,
    and the active edge-weight preset.
    """

    routing_option: RouteOption = RouteOption.USE_GATES
    max_fatigue: int = 30
    avoid_systems: list[int] = field(default_factory=list)
    way_points: list[Waypoint] = field(default_factory=list)
    alt_system_set: set[int] = field(default_factory=set)
    ship: Any = None
    edge_weight_set: EdgeWeights | None = None
    pilot: str = ""
    start_fatigue: int = 0
    start_cooldown: int = 0
    wait_weight: int = 0


@dataclass(slots=True)
class DynamicUserData:
    """User-maintained dynamic data persisted in settings storage.

    This is the settings-side collection of custom ships, pilots, saved routes,
    edge-weight presets, ESI keys, and fleet/standing presets.
    """

    ship_variants: dict[str, Any] = field(default_factory=dict)
    pilots: dict[str, Pilot] = field(default_factory=dict)
    saved_routes: list[SavedRoute] = field(default_factory=list)
    characters: list[Any] = field(default_factory=list)
    edge_weight_sets: dict[str, EdgeWeights] = field(default_factory=dict)
    esi_keys: dict[str, Any] = field(default_factory=dict)
    fleet_filter_presets: list[Any] = field(default_factory=list)
    fleet_invite_presets: list[Any] = field(default_factory=list)
    standing_sources: list[Any] = field(default_factory=list)
    standings_prio_method: Any = None


@dataclass(slots=True)
class SavedRoute:
    """Saved route definition and its last-used planner parameters."""

    name: str = ""
    waypoints: list[Waypoint] = field(default_factory=list)
    start: Any = None
    end: Any = None
    favourite: bool = False
    time: Any = None
    route_parameters: RouteParameters = field(default_factory=RouteParameters)


@dataclass(slots=True)
class Vertex:
    """One node in the router's pathfinding graph.

    The fields track system identity, accumulated cost/time, estimated fatigue,
    jump-cooldown estimate, the hop type, and the predecessor system.
    """

    system_id: int
    cost: float = 0.0
    time: float = 0.0
    est_fatigue: float = 0.0
    est_jd_cooldown: float = 0.0
    jump_type: JumpType = JumpType.NONE
    path_system_id: int | None = None


@dataclass(slots=True)
class DynamicStore:
    """Persisted runtime data loaded from `dynamic_testing.pbuf`.

    The store holds live jump bridges, wormholes, standings, offices, API
    caches, incursion/beacon/jammer snapshots, citadels, ESI type metadata,
    the refresh token, saved routes, edge weights, pilots, user data, and
    plugin payloads.
    """

    incursions: dict[Any, Any] = field(default_factory=dict)
    cyno_beacons: dict[Any, CynoBeacon] = field(default_factory=dict)
    cyno_jammers: dict[Any, Any] = field(default_factory=dict)
    jump_bridges: list[JumpBridge] = field(default_factory=list)
    wormholes: list[Any] = field(default_factory=list)
    standings: list[Standing] = field(default_factory=list)
    offices: list[Any] = field(default_factory=list)
    api_data: Any = None
    used_wiki: bool = False
    checked_version: bool = False
    last_version_check: Any = None
    last_bridge_update: Any = None
    serialized_incursions: list[Any] = field(default_factory=list)
    serialized_beacons: list[Any] = field(default_factory=list)
    serialized_jammers: list[Any] = field(default_factory=list)
    citadels: list[Citadel] = field(default_factory=list)
    esi_types: dict[int, Any] = field(default_factory=dict)
    gice_refresh_token: str = ""
    saved_routes: list[SavedRoute] = field(default_factory=list)
    edge_weights: EdgeWeights = field(default_factory=EdgeWeights)
    pilots: list[Pilot] = field(default_factory=list)
    user_data: DynamicUserData = field(default_factory=DynamicUserData)
    plugin_data: dict[str, str] = field(default_factory=dict)
    universe_graph: Any = None


def set_active_dynamic_store(store: DynamicStore | None) -> None:
    """Register the currently loaded dynamic user-data store."""

    global ACTIVE_DYNAMIC_STORE
    ACTIVE_DYNAMIC_STORE = store


def get_active_dynamic_store() -> DynamicStore | None:
    """Return the currently registered dynamic user-data store, if any."""

    return ACTIVE_DYNAMIC_STORE
