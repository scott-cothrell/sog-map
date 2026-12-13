#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from gts.models.dynamic import RouteParameters
from gts.routing.hybrid_router import HybridRouter
from gts.routing.jump_router import JumpRouter


def select_router(parameters: RouteParameters, forced: str | None = None):
    if forced == "jump":
        return JumpRouter(parameters)
    return HybridRouter(parameters)

