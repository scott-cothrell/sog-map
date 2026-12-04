from __future__ import annotations

from gts.models.dynamic import RouteParameters
from gts.routing.hybrid_router import HybridRouter
from gts.routing.jump_router import JumpRouter


def select_router(parameters: RouteParameters, forced: str | None = None):
    if forced == "jump":
        return JumpRouter(parameters)
    return HybridRouter(parameters)

