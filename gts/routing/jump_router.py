#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from dataclasses import dataclass
import heapq
from math import ceil
from typing import Any

from gts.models.dynamic import EdgeWeights, JumpType, RouteOption, RouteParameters, Vertex, Waypoint
from gts.models.static import SolarSystem, get_active_static_store
from gts.routing.interfaces import Router
from gts.routing.jump_drive import get_distance_ly, get_estimated_fatigue, get_fuel, get_hop_time_seconds, get_jump_range


@dataclass(slots=True)
class _PathState:
    cost: float
    time: float
    fatigue: float
    cooldown: float
    previous_system_id: int | None
    jump_type: JumpType


class JumpRouter(Router):
    """Jump-drive route planner over the active static universe store."""

    def __init__(self, parameters: RouteParameters):
        self.parameters = parameters
        self.store = get_active_static_store()
        self.edge_weights = parameters.edge_weight_set or EdgeWeights()
        self.ship = parameters.ship
        self.pilot = parameters.pilot
        self.jump_range_ly = get_jump_range(self.ship, self.pilot)
        self.base_fuel = get_fuel(1.0, self.ship, self.pilot)
        self._distance_cache: dict[tuple[int, int], float] = {}
        self._neighbor_cache: dict[int, list[SolarSystem]] = {}

    def get_shortest_path(self, start_system_ids: set[int], end_waypoints: set[Waypoint]) -> tuple[float, list[Vertex]]:
        store = self._require_store()
        if not start_system_ids or not end_waypoints:
            return 0.0, []

        target_ids = {self._waypoint_system_id(waypoint) for waypoint in end_waypoints}
        target_ids = {system_id for system_id in target_ids if system_id is not None}
        if not target_ids:
            return 0.0, []

        if start_system_ids & target_ids:
            return 0.0, []

        avoid_system_ids = {int(system_id) for system_id in self.parameters.avoid_systems}
        if not self.jump_range_ly:
            raise ValueError("Selected ship does not have a usable jump range.")

        best_cost: dict[int, float] = {}
        states: dict[int, _PathState] = {}
        heap: list[tuple[float, float, int]] = []

        for system_id in start_system_ids:
            system = store.systems_index.get(system_id)
            if system is None:
                continue
            if system_id in avoid_system_ids or not self._system_allowed(system):
                continue
            state = _PathState(
                cost=0.0,
                time=0.0,
                fatigue=0.0,
                cooldown=0.0,
                previous_system_id=None,
                jump_type=JumpType.NONE,
            )
            best_cost[system_id] = 0.0
            states[system_id] = state
            heapq.heappush(heap, (0.0, self._heuristic(system, target_ids), system_id))

        while heap:
            current_cost, _, system_id = heapq.heappop(heap)
            if current_cost > best_cost.get(system_id, float("inf")):
                continue

            if system_id in target_ids:
                return self._reconstruct_route(system_id, states)

            current_system = store.systems_index.get(system_id)
            if current_system is None:
                continue

            for neighbor in self._neighbors(current_system):
                if neighbor.id in avoid_system_ids or not self._system_allowed(neighbor):
                    continue
                distance_ly = self._distance(current_system, neighbor)
                if distance_ly <= 0.0 or distance_ly > self.jump_range_ly:
                    continue

                step_cost = self._step_cost(distance_ly, neighbor)
                next_cost = current_cost + step_cost
                if next_cost >= best_cost.get(neighbor.id, float("inf")):
                    continue

                previous_state = states[system_id]
                next_fatigue, next_cooldown = get_estimated_fatigue(previous_state.fatigue, distance_ly, self.ship)
                next_time = previous_state.time + get_hop_time_seconds(distance_ly)
                states[neighbor.id] = _PathState(
                    cost=next_cost,
                    time=next_time,
                    fatigue=next_fatigue,
                    cooldown=next_cooldown,
                    previous_system_id=system_id,
                    jump_type=JumpType.JUMP_DRIVE,
                )
                best_cost[neighbor.id] = next_cost
                heapq.heappush(heap, (next_cost, next_cost + self._heuristic(neighbor, target_ids), neighbor.id))

        raise ValueError("No jump-drive route could be found for the requested endpoints.")

    def _require_store(self):
        if self.store is None:
            raise RuntimeError("No active static store is loaded. Call load_static_store_from_sde() first.")
        return self.store

    def _waypoint_system_id(self, waypoint: Waypoint) -> int | None:
        system = waypoint.system
        if isinstance(system, int):
            return system
        if isinstance(system, SolarSystem):
            return system.id
        return getattr(system, "id", getattr(system, "system_id", None))

    def _neighbors(self, system: SolarSystem) -> list[SolarSystem]:
        cached = self._neighbor_cache.get(system.id)
        if cached is not None:
            return cached
        store = self._require_store()
        neighbors: list[SolarSystem] = []
        for candidate in store.systems_index.values():
            if candidate.id == system.id:
                continue
            if candidate.coordinates is None or system.coordinates is None:
                continue
            if self._distance(system, candidate) <= self.jump_range_ly:
                neighbors.append(candidate)
        self._neighbor_cache[system.id] = neighbors
        return neighbors

    def _distance(self, system_a: SolarSystem, system_b: SolarSystem) -> float:
        key = (system_a.id, system_b.id)
        distance = self._distance_cache.get(key)
        if distance is None:
            distance = get_distance_ly(system_a, system_b)
            self._distance_cache[key] = distance
            self._distance_cache[(system_b.id, system_a.id)] = distance
        return distance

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

    def _step_cost(self, distance_ly: float, destination: SolarSystem) -> float:
        cost = distance_ly / 100.0 + max(float(self.edge_weights.jump_default), 1.0)
        if destination.stations and self.parameters.ship and getattr(self.parameters.ship, "can_dock", False):
            cost = min(cost, float(self.edge_weights.jump_station))
        return cost

    def _heuristic(self, system: SolarSystem, target_ids: set[int]) -> float:
        if not target_ids or self.jump_range_ly <= 0.0:
            return 0.0
        distances = []
        for target_id in target_ids:
            if target_id == system.id:
                return 0.0
            target = self._require_store().systems_index.get(target_id)
            if target is None:
                continue
            distances.append(self._distance(system, target))
        if not distances:
            return 0.0
        remaining = min(distances)
        jumps = ceil(remaining / self.jump_range_ly)
        return float(jumps) * max(float(self.edge_weights.jump_default), 1.0)

    def _reconstruct_route(self, target_system_id: int, states: dict[int, _PathState]) -> tuple[float, list[Vertex]]:
        store = self._require_store()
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
