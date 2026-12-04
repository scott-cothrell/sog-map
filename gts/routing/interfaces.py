from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Iterable

from gts.models.dynamic import RouteParameters, Vertex, Waypoint


class Router(ABC):
    @abstractmethod
    def get_shortest_path(self, start_system_ids: set[int], end_waypoints: set[Waypoint]) -> tuple[float, list[Vertex]]:
        raise NotImplementedError


@dataclass(slots=True)
class RouterResult:
    cost: float
    route: list[Vertex]

