#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from dataclasses import dataclass
import heapq
from typing import Iterable

from gts.models.dynamic import (
    EdgeWeights,
    JumpType,
    RouteOption,
    RouteParameters,
    Vertex,
    Waypoint,
    get_active_dynamic_store,
)
from gts.models.static import SolarSystem, get_active_static_store
from gts.routing.interfaces import Router


@dataclass(slots=True)
class _PathState:
    cost: float
    time: float
    fatigue: float
    cooldown: float
    previous_system_id: int | None
    jump_type: JumpType


class HybridRouter(Router):
    """Route planner over stargates plus live jump bridges."""

    def __init__(self, parameters: RouteParameters):
        self.parameters = parameters
        self.static_store = get_active_static_store()
        self.edge_weights = parameters.edge_weight_set or EdgeWeights()
        self._gate_neighbors: dict[int, list[int]] = {}
        self._bridge_neighbors: dict[int, list[int]] = {}

    def get_shortest_path(self, start_system_ids: set[int], end_waypoints: set[Waypoint]) -> tuple[float, list[Vertex]]:
        store = self._require_static_store()
        self._build_adjacency()
        if not start_system_ids or not end_waypoints:
            return 0.0, []

        target_ids = {system_id for system_id in (self._waypoint_system_id(waypoint) for waypoint in end_waypoints) if system_id is not None}
        if not target_ids:
            return 0.0, []
        if start_system_ids & target_ids:
            return 0.0, []

        avoid_system_ids = {int(system_id) for system_id in self.parameters.avoid_systems}
        best_cost: dict[int, float] = {}
        states: dict[int, _PathState] = {}
        heap: list[tuple[float, int]] = []

        for system_id in start_system_ids:
            system = store.systems_index.get(system_id)
            if system is None or system_id in avoid_system_ids or not self._system_allowed(system):
                continue
            states[system_id] = _PathState(
                cost=0.0,
                time=0.0,
                fatigue=0.0,
                cooldown=0.0,
                previous_system_id=None,
                jump_type=JumpType.NONE,
            )
            best_cost[system_id] = 0.0
            heapq.heappush(heap, (0.0, system_id))

        while heap:
            current_cost, system_id = heapq.heappop(heap)
            if current_cost > best_cost.get(system_id, float("inf")):
                continue
            if system_id in target_ids:
                return self._reconstruct_route(system_id, states)

            current_system = store.systems_index.get(system_id)
            if current_system is None:
                continue

            for neighbor_id, jump_type in self._neighbors(system_id):
                if neighbor_id in avoid_system_ids:
                    continue
                neighbor = store.systems_index.get(neighbor_id)
                if neighbor is None or not self._system_allowed(neighbor):
                    continue

                step_cost = self._step_cost(current_system, neighbor, jump_type)
                next_cost = current_cost + step_cost
                if next_cost >= best_cost.get(neighbor_id, float("inf")):
                    continue

                previous_state = states[system_id]
                states[neighbor_id] = _PathState(
                    cost=next_cost,
                    time=previous_state.time,
                    fatigue=previous_state.fatigue,
                    cooldown=previous_state.cooldown,
                    previous_system_id=system_id,
                    jump_type=jump_type,
                )
                best_cost[neighbor_id] = next_cost
                heapq.heappush(heap, (next_cost, neighbor_id))

        raise ValueError("No gate or jump-bridge route could be found for the requested endpoints.")

    def _require_static_store(self):
        if self.static_store is None:
            raise RuntimeError("No active static store is loaded. Call load_static_store_from_sde() first.")
        return self.static_store

    def _waypoint_system_id(self, waypoint: Waypoint) -> int | None:
        system = waypoint.system
        if isinstance(system, int):
            return system
        if isinstance(system, SolarSystem):
            return system.id
        return getattr(system, "id", getattr(system, "system_id", None))

    def _build_adjacency(self) -> None:
        self._gate_neighbors.clear()
        self._bridge_neighbors.clear()

        store = self.static_store
        if store is not None:
            for system in store.systems_index.values():
                targets = []
                for gate in system.stargates:
                    targets.append(gate.destination_system_id)
                self._gate_neighbors[system.id] = targets

        # Dynamic data can be loaded or refreshed after this router is created.
        dynamic_store = get_active_dynamic_store()
        if dynamic_store is None:
            return

        for bridge in dynamic_store.jump_bridges:
            if not bridge.online or bridge.from_system_id == bridge.to_system_id:
                continue
            if bridge.from_system_id not in store.systems_index or bridge.to_system_id not in store.systems_index:
                continue
            self._bridge_neighbors.setdefault(bridge.from_system_id, []).append(bridge.to_system_id)
            self._bridge_neighbors.setdefault(bridge.to_system_id, []).append(bridge.from_system_id)

    def _neighbors(self, system_id: int) -> Iterable[tuple[int, JumpType]]:
        routing = self.parameters.routing_option
        if not routing & (RouteOption.USE_GATES | RouteOption.USE_BRIDGES):
            routing |= RouteOption.USE_GATES | RouteOption.USE_BRIDGES

        if routing & RouteOption.USE_GATES:
            for neighbor_id in self._gate_neighbors.get(system_id, []):
                yield neighbor_id, JumpType.GATE

        if routing & RouteOption.USE_BRIDGES:
            for neighbor_id in self._bridge_neighbors.get(system_id, []):
                yield neighbor_id, JumpType.BRIDGE

    def _system_allowed(self, system: SolarSystem) -> bool:
        routing = self.parameters.routing_option
        security = system.security
        if security is None:
            return True
        if routing & RouteOption.AVOID_NULL_SEC and security <= 0.0:
            return False
        if routing & RouteOption.AVOID_LOW_SEC and 0.0 < security < 0.5:
            return False
        if routing & RouteOption.AVOID_HIGH_SEC and security >= 0.5:
            return False
        return True

    def _step_cost(self, source: SolarSystem, destination: SolarSystem, jump_type: JumpType) -> float:
        routing = self.parameters.routing_option
        if jump_type == JumpType.BRIDGE:
            cost = float(self.edge_weights.jump_bridge)
        else:
            cost = float(self.edge_weights.gate_default)

        if routing & RouteOption.PREFER_SAFER:
            security = destination.security if destination.security is not None else 0.0
            if security < 0.5:
                cost += (0.5 - security) * 10.0
        return cost

    def _reconstruct_route(self, target_system_id: int, states: dict[int, _PathState]) -> tuple[float, list[Vertex]]:
        path_ids: list[int] = []
        cursor: int | None = target_system_id
        while cursor is not None:
            path_ids.append(cursor)
            cursor = states[cursor].previous_system_id
        path_ids.reverse()

        route: list[Vertex] = []
        for system_id in path_ids:
            state = states[system_id]
            route.append(
                Vertex(
                    system_id=system_id,
                    cost=state.cost,
                    time=state.time,
                    est_fatigue=state.fatigue,
                    est_jd_cooldown=state.cooldown,
                    jump_type=state.jump_type,
                    path_system_id=state.previous_system_id,
                )
            )

        if route:
            route[-1].jump_type |= JumpType.WAYPOINT
        return route[-1].cost if route else 0.0, route
