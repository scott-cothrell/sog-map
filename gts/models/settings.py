#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntFlag
from typing import Any

from gts.models.dynamic import DynamicUserData, RouteOption


class UserSetting(IntFlag):
    """Bitflags for persisted UI preferences and startup behavior."""

    NotFirstRun = 1
    SuppressRouteClipboardPopUp = 2
    SuppressMidpointsClipboardPopUp = 4
    MinimzeWindowToNotifictionBar = 8
    MinimzeWindowToNotifictionBarPopupShown = 16
    ExperimentalRouter = 32
    IgbTrackCharacters = 64
    MapShowCharacters = 128
    IgbAllowNetwork = 256
    ApiAutoUpdate = 512
    SimpleMode = 1024
    WelcomeScreenShown = 2048
    HoverDetailPanel = 4096
    ClipboardWatch = 8192
    ClipboardWatchAsked = 16384


@dataclass(slots=True)
class MapColorScheme:
    """Saved color palette used by the map and related overlays."""

    name: str = ""
    background_color: int = 0
    system_text_color: int = 0
    cyno_beacon_color: int = 0
    gate_generic_color: int = 0
    gate_constellation_color: int = 0
    jump_bridge_route_color: int = 0
    gate_region_color: int = 0
    gate_route_color: int = 0
    jump_route_color: int = 0
    high_sec_detail_color: int = 0
    low_sec_detail_color: int = 0
    null_sec_detail_color: int = 0
    minimap_background_color: int = 0
    minimap_border_color: int = 0
    minimap_focus_outline_color: int = 0
    minimap_focus_background_color: int = 0
    wormhole_color: int = 0


@dataclass(slots=True)
class ViewportSettings:
    """Saved viewport rendering preferences for map display."""

    name: str = ""
    map_label_font_family: str = ""
    system_label_font_family: str = ""
    detail_text_font_family: str = ""
    margin: tuple[int, int] | None = None
    line_thickness: int = 0
    show_region_names: bool = False
    show_const_names: bool = False
    show_system_names: bool = False
    show_system_details: bool = False
    show_jumpbridges: bool = False
    show_hostile_jumpbridges: bool = False
    show_circles: bool = False
    show_sov_circles: bool = False
    show_standing_circles: bool = False
    show_pos_status_circles: bool = False
    show_cyno_generators: bool = False
    show_mini_map: bool = False
    lock_mini_map: bool = False
    show_cyno_jammers: bool = False
    show_incursions: bool = False
    show_trig_gates: bool = False
    show_gates: bool = False
    show_wormholes: bool = False
    detail_text: str = ""
    system_marker_size: int = 0
    system_marker_thickness: int = 0
    system_circle_size: int = 0
    show_voronoi: bool = False
    color_empire: bool = False
    show_fw: bool = False
    show_sov_voro: bool = False
    show_standing_voro: bool = False
    voronoi_opacity: int = 0
    custom_detail_format: str = ""
    use_ihub_colors: bool = False


@dataclass(slots=True)
class MainWindowState:
    """Main window geometry and selection state."""

    map_scale: float = 0.50001
    selected_system: int = 0
    selected_tab: int = 0
    window_location: tuple[int, int] | None = None
    window_size: tuple[int, int] | None = None
    window_state: str = ""
    x: int = 0
    y: int = 0
    zoom_level: int = 0
    always_on_top: bool = False


@dataclass(slots=True)
class ManualJumpPlannerState:
    """Persisted state for the manual jump planner panel."""

    jump_destination_system_id: int = 0
    jdc: int = 0
    jfc: int = 0
    jf: int = 0
    ship: str = ""


@dataclass(slots=True)
class GenericRouteSetupState:
    """Shared route setup state used by route-related panes."""

    saved_options: RouteOption = RouteOption(0)
    edge_weight_set: str = ""
    max_fatigue: int = 0
    wait_weight: int = 0
    smart_mode: bool = False


@dataclass(slots=True)
class RoutePlannerState(GenericRouteSetupState):
    """Route planner state including endpoints, ship, and pilot context."""

    ship: str = ""
    pilot: str = ""
    destination_system_id: int = 0
    starting_system_id: int = 0
    default_wp_wait_time: int = 0


@dataclass(slots=True)
class ViewportTabState:
    """Tabbed viewport layout and selected tab index."""

    tab_states: list[RoutePlannerState] = field(default_factory=list)
    selected_index: int = 0


@dataclass(slots=True)
class FloatingWindowState:
    """Minimal metadata for detached floating windows."""

    title: str = ""


@dataclass(slots=True)
class ApplicationState:
    """Top-level application UI state persisted to settings storage."""

    mjp_state: Any = field(default_factory=ManualJumpPlannerState)
    mw_state: Any = field(default_factory=MainWindowState)
    rp_state: Any = field(default_factory=RoutePlannerState)
    tab_state: Any = field(default_factory=ViewportTabState)
    igb_state: Any = field(default_factory=GenericRouteSetupState)
    floating_windows: list[FloatingWindowState] = field(default_factory=list)

    def load_default_settings(self) -> None:
        self.mw_state = MainWindowState(
            map_scale=0.50001,
            selected_system=30000142,
            selected_tab=0,
            window_location=(10, 10),
            window_size=None,
            zoom_level=8,
            always_on_top=False,
        )
        self.rp_state = RoutePlannerState(
            ship="Rifter",
            pilot="Default",
            edge_weight_set="Default",
            saved_options=RouteOption.USE_BRIDGES
            | RouteOption.USE_GATES
            | RouteOption.USE_JUMP_DRIVE
            | RouteOption.USE_BEACONS
            | RouteOption.USE_STATIONS,
            max_fatigue=60,
            default_wp_wait_time=0,
        )
        self.tab_state = ViewportTabState()
        self.mjp_state = ManualJumpPlannerState(jdc=5, jf=5, jfc=5, ship="Capital")
        self.igb_state = GenericRouteSetupState(
            max_fatigue=60,
            edge_weight_set="Default",
            saved_options=RouteOption.TIME_OPTIMIZED,
            wait_weight=0,
            smart_mode=True,
        )
        self.floating_windows = []


@dataclass(slots=True)
class UserSettings:
    """Entire persisted settings payload loaded from `settings_testing.pbuf`."""

    user_map_color_schemes: dict[str, MapColorScheme] = field(default_factory=dict)
    user_viewport_styles: dict[str, ViewportSettings] = field(default_factory=dict)
    app_state: ApplicationState = field(default_factory=ApplicationState)
    active_map_color_scheme: str = ""
    active_viewport_style: str = ""
    user_data: Any = field(default_factory=DynamicUserData)
    user_settings: UserSetting = UserSetting(0)
    default_fleet_color: int = 0
