#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import argparse
import json
import math
from datetime import datetime, timezone
from html import escape
from pathlib import Path
import sys
import time
from typing import Any, Iterable

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsView,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QStatusBar,
    QToolBar,
    QComboBox,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QLabel,
    QSizePolicy,
    QToolButton,
    QPushButton,
    QMenu,
    QWidgetAction,
    QVBoxLayout,
    QWidget,
)

from gts.persistence.bridge_wiki import load_bridge_file
from gts.persistence.evescout import fetch_hub_connections
from gts.persistence.pbuf import decode_dynamic_store, resolve_default_dynamic_store_path
from gts.persistence.sovereignty import (
    SovereigntyClaim,
    fetch_sovereignty,
    holder_names_cache_ttl,
    holder_names_expires_at,
    sovereignty_claims_cache_ttl,
    sovereignty_claims_expires_at,
    sovereignty_fetch_errors,
)

PROGRAM_NAME = "SOG - Son of Garpa"
PROGRAM_VERSION = "0.2"
UNIVERSE_CENTER_SYSTEM = "Jita"
DEFAULT_FOCUS_JUMPS = 2


class EvEScoutFetchThread(QThread):
    result_ready = Signal(object, object)

    def run(self) -> None:
        try:
            connections = fetch_hub_connections()
            self.result_ready.emit((connections, datetime.now(timezone.utc)), None)
        except Exception as exc:
            self.result_ready.emit(None, str(exc))


class SovereigntyFetchThread(QThread):
    result_ready = Signal(object, object, object, object, object)

    def run(self) -> None:
        try:
            claims = fetch_sovereignty()
            claims_error, names_error = sovereignty_fetch_errors()
            self.result_ready.emit(
                claims, claims_error, names_error,
                sovereignty_claims_cache_ttl(), holder_names_cache_ttl(),
            )
        except Exception as exc:
            self.result_ready.emit({}, str(exc), None, None, None)


@dataclass(frozen=True, slots=True)
class MapSystem:
    id: int
    name: str
    region_id: int
    constellation_id: int
    security: float | None
    x: float
    y: float
    z: float
    has_station: bool = False
    region_name: str = ""
    security_class: str = ""
    faction_id: int | None = None
    wormhole_class_id: int | None = None
    planet_count: int = 0
    stargate_count: int = 0
    station_count: int = 0


def _iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as source:
        for line in source:
            if line.strip():
                yield json.loads(line)


def load_universe(
    sde_dir: Path,
    center_name: str = UNIVERSE_CENTER_SYSTEM,
    focus_jumps: int = DEFAULT_FOCUS_JUMPS,
):
    """Load compact coordinates and gate connections for the full SDE universe."""

    station_counts: dict[int, int] = {}
    station_path = sde_dir / "npcStations.jsonl"
    if station_path.exists():
        for row in _iter_jsonl(station_path):
            system_id = row.get("solarSystemID", row.get("systemID"))
            if isinstance(system_id, int):
                station_counts[system_id] = station_counts.get(system_id, 0) + 1

    region_names: dict[int, str] = {}
    region_path = sde_dir / "mapRegions.jsonl"
    if region_path.exists():
        for row in _iter_jsonl(region_path):
            region_id = row.get("_key", row.get("id", row.get("regionID")))
            value = row.get("name", "")
            name = value.get("en", "") if isinstance(value, dict) else str(value)
            if isinstance(region_id, int) and name:
                region_names[region_id] = name

    systems: dict[int, MapSystem] = {}
    names: dict[str, int] = {}
    for row in _iter_jsonl(sde_dir / "mapSolarSystems.jsonl"):
        key = row.get("_key", row.get("id", row.get("solarSystemID")))
        position = row.get("position2D") or row.get("position")
        name = row.get("name", "")
        if isinstance(name, dict):
            name = name.get("en", next(iter(name.values()), ""))
        if not isinstance(key, int) or not isinstance(position, dict):
            continue
        x, y = position.get("x"), position.get("y")
        z = position.get("z", 0.0)
        if not all(isinstance(value, (int, float)) for value in (x, y, z)):
            continue
        security = row.get("securityStatus")
        system = MapSystem(
            id=key,
            name=str(name),
            region_id=int(row.get("regionID", 0)),
            constellation_id=int(row.get("constellationID", 0)),
            security=float(security) if isinstance(security, (int, float)) else None,
            x=float(x),
            y=float(y),
            z=float(z),
            has_station=key in station_counts,
            region_name=region_names.get(int(row.get("regionID", 0)), ""),
            security_class=str(row.get("securityClass", "")),
            faction_id=row.get("factionID") if isinstance(row.get("factionID"), int) else None,
            wormhole_class_id=row.get("wormholeClassID") if isinstance(row.get("wormholeClassID"), int) else None,
            planet_count=len(row.get("planetIDs") or []),
            stargate_count=len(row.get("stargateIDs") or []),
            station_count=station_counts.get(key, 0),
        )
        systems[key] = system
        names[system.name.casefold()] = key

    center_id = names.get(center_name.casefold())
    if center_id is None:
        raise ValueError(f"System '{center_name}' was not found in {sde_dir}")

    adjacency: dict[int, set[int]] = {}
    edges: set[tuple[int, int, str]] = set()
    for row in _iter_jsonl(sde_dir / "mapStargates.jsonl"):
        source = row.get("solarSystemID", row.get("systemID"))
        destination = (row.get("destination") or {}).get("solarSystemID", row.get("destinationSystemID"))
        if not isinstance(source, int) or not isinstance(destination, int) or source not in systems or destination not in systems:
            continue
        a, b = systems[source], systems[destination]
        kind = "region" if a.region_id != b.region_id else "constellation" if a.constellation_id != b.constellation_id else "local"
        edges.add((min(source, destination), max(source, destination), kind))
        adjacency.setdefault(source, set()).add(destination)
        adjacency.setdefault(destination, set()).add(source)

    distances = {center_id: 0}
    queue = deque([center_id])
    while queue:
        system_id = queue.popleft()
        for neighbor_id in adjacency.get(system_id, ()):
            if neighbor_id not in distances:
                distances[neighbor_id] = distances[system_id] + 1
                queue.append(neighbor_id)
    focus_ids = {system_id for system_id, distance in distances.items() if distance <= focus_jumps}
    return systems, edges, center_id, distances, focus_ids, adjacency


class RoutePlannerDialog(QDialog):
    """Small gate-route form; the map window owns route calculation and display."""

    def __init__(self, systems: dict[int, MapSystem], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Route Planner")
        self.setMinimumWidth(380)
        self._systems = systems
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.start = QLineEdit()
        self.start.setPlaceholderText("e.g. Jita")
        self.destination = QLineEdit()
        self.destination.setPlaceholderText("e.g. Amarr")
        self.waypoints = QLineEdit()
        self.waypoints.setPlaceholderText("Comma-separated systems, optional")
        self.avoids = QLineEdit()
        self.avoids.setPlaceholderText("Comma-separated systems, optional")
        form.addRow("Start system", self.start)
        form.addRow("Destination", self.destination)
        form.addRow("Waypoints", self.waypoints)
        form.addRow("Systems to avoid", self.avoids)
        layout.addLayout(form)
        security_filters = QHBoxLayout()
        self.avoid_high = QCheckBox("Avoid Hi-Sec")
        self.avoid_low = QCheckBox("Avoid Low-Sec")
        self.avoid_null = QCheckBox("Avoid Null-Sec")
        for checkbox in (self.avoid_high, self.avoid_low, self.avoid_null):
            security_filters.addWidget(checkbox)
        layout.addLayout(security_filters)
        buttons = QHBoxLayout()
        self.find_button = QPushButton("Find Route")
        self.clear_button = QPushButton("Clear Route")
        buttons.addWidget(self.find_button)
        buttons.addWidget(self.clear_button)
        layout.addLayout(buttons)
        self.summary = QLabel("Enter start and destination systems. Waypoints are visited in listed order.")
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.destination.returnPressed.connect(self.find_button.click)


def _security_color(security: float | None) -> QColor:
    # SOG's security scheme uses rounded tenths, with cyan/green high sec,
    # yellow/orange low sec, and dark blue null sec.
    palette = (
        "#00163d", "#d14600", "#d15900", "#d16e00", "#d19b00",
        "#dcc800", "#88d71a", "#37d237", "#32e6b4", "#32e6e6", "#32ffff",
    )
    index = max(0, min(10, round(max(security or 0.0, 0.0) * 10)))
    if index == 0:
        return QColor("#f0f0f0")
    return QColor(palette[index])


class SystemItem(QGraphicsItem):
    MARKER_RADIUS = 4.2

    def __init__(
        self, system: MapSystem, position: QPointF, hops: int | None, is_center: bool,
        center_name: str = UNIVERSE_CENTER_SYSTEM,
    ):
        super().__init__()
        self.system = system
        self.hops = hops
        self.is_center = is_center
        self.setPos(position)
        self.setZValue(3)
        security_text = f"{system.security:.2f}" if system.security is not None else "Unknown"
        details = [
            system.name,
            f"System ID: {system.id}",
            f"Security: {security_text}" + (f" ({system.security_class})" if system.security_class else ""),
            f"Region: {system.region_name}" if system.region_name else f"Region ID: {system.region_id}",
            f"Constellation ID: {system.constellation_id}",
            f"Planets: {system.planet_count}",
            f"Stargates: {system.stargate_count}",
            f"NPC stations: {system.station_count}",
        ]
        if system.faction_id is not None:
            details.append(f"Faction ID: {system.faction_id}")
        if system.wormhole_class_id is not None:
            space_type = {7: "High-Sec", 8: "Low Sec", 9: "Null-Sec"}.get(
                system.wormhole_class_id,
                f"Wormhole class {system.wormhole_class_id}",
            )
            details.append(f"Space type: {space_type}")
        if hops is not None:
            details.append(f"Gate jumps from {center_name}: {hops}")
        self._details = details
        self.set_sovereignty(None)
        self._label_side = (system.id % 8)

    def set_sovereignty(self, claim: SovereigntyClaim | None) -> None:
        holder = claim.display() if claim is not None else "Unknown"
        self.setToolTip("\n".join([*self._details, f"Sovereignty: {holder}"]))

    def boundingRect(self) -> QRectF:
        return QRectF(-65, -27, 145, 53)

    def shape(self) -> QPainterPath:
        """Restrict hover and picking to the visible system marker, not its label."""
        marker_shape = QPainterPath()
        marker_shape.addEllipse(QPointF(0, 0), 13.0, 13.0)
        return marker_shape

    def paint(self, painter: QPainter, option, widget=None) -> None:
        del option, widget
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        zoom = painter.worldTransform().m11()
        security_color = _security_color(self.system.security)

        # SOG draws a broad, faint system circle behind a compact marker.
        painter.setPen(QPen(QColor(170, 183, 204, 38), 1.0))
        painter.setBrush(QBrush(QColor(88, 111, 143, 28)))
        painter.drawEllipse(QPointF(0, 0), 13.0, 13.0)

        marker_pen = QPen(security_color, 1.4 if self.is_center else 1.0)
        if self.is_center:
            marker_pen.setColor(QColor("#f4ea41"))
            marker_pen.setWidthF(2.0)
        painter.setPen(marker_pen)
        if self.system.has_station:
            painter.setBrush(QBrush(security_color))
            side = self.MARKER_RADIUS * 1.5
            painter.drawRect(QRectF(-side, -side, side * 2, side * 2))
        else:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QPointF(0, 0), self.MARKER_RADIUS, self.MARKER_RADIUS)
        painter.setPen(QPen(QColor("#f4f6fa"), 1.2))
        painter.drawPoint(QPointF(0, 0))

        if zoom < 0.35:
            return
        # Wormhole space is dense: stage system labels by zoom so its overview
        # remains a readable spatial map rather than a wall of text.
        if self.system.name.startswith("J") and len(self.system.name) == 7 and self.system.name[1:].isdigit() and zoom < 0.35:
            return
        name_font = QFont("Segoe UI", 8, QFont.Weight.DemiBold if self.is_center else QFont.Weight.Normal)
        detail_font = QFont("Segoe UI", 7)
        painter.setFont(name_font)
        metrics = painter.fontMetrics()
        name_width = metrics.horizontalAdvance(self.system.name)
        painter.setFont(detail_font)
        detail = f"{self.system.security:.1f}" if self.system.security is not None else "?"
        detail_width = painter.fontMetrics().horizontalAdvance(detail)

        label_width = max(name_width, detail_width)
        label_x = -label_width / 2
        label_y = self.MARKER_RADIUS + 14

        name_rect = QRectF(label_x, label_y - 9, label_width, 11)
        painter.setFont(name_font)
        painter.setPen(QColor("#e4e8ee"))
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, self.system.name)
        detail_color = QColor("#df4145") if (self.system.security or 0.0) <= 0.0 else security_color
        detail_rect = QRectF(label_x, label_y + 2, label_width, 10)
        painter.setFont(detail_font)
        painter.setPen(detail_color)
        painter.drawText(detail_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, detail)


class CurvedLink(QGraphicsPathItem):
    def __init__(self, start: QPointF, end: QPointF, color: QColor, tooltip: str = ""):
        path = QPainterPath(start)
        delta = end - start
        normal = QPointF(-delta.y(), delta.x())
        length = max((delta.x() ** 2 + delta.y() ** 2) ** 0.5, 1.0)
        normal *= min(0.18, 20.0 / length)
        path.cubicTo(start + delta * 0.33 + normal, start + delta * 0.67 + normal, end)
        super().__init__(path)
        pen = QPen(color, 1.8, Qt.PenStyle.DashLine)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self.setPen(pen)
        self.setZValue(1)
        if tooltip:
            self.setToolTip(tooltip)


def _watermark_style(zoom: float, base_font_size: int) -> tuple[float, int]:
    """Return scene font size and opacity using SOG's zoom curve."""
    scale = max(0.05, abs(zoom))
    screen_font_size = base_font_size if scale >= 0.9 else base_font_size * (scale + 0.08)
    scene_font_size = screen_font_size / scale
    alpha = min(255, 89 + int(max(0.0, 0.5 - scale) * 400))
    return scene_font_size, alpha


class RegionWatermarkItem(QGraphicsItem):
    """Region name drawn with SOG-like zoom-scaled size and opacity."""

    def __init__(self, name: str, position: QPointF, base_font_size: int):
        super().__init__()
        self.name = name
        self.base_font_size = base_font_size
        self.setPos(position)
        self.setZValue(-1)

        max_font = QFont("Segoe UI")
        max_font.setPointSize(round(base_font_size * 2.6))
        max_font.setBold(True)
        metrics = QFontMetricsF(max_font)
        width = metrics.horizontalAdvance(name) + 12
        height = metrics.height() + 12
        self._bounds = QRectF(-width / 2, -height / 2, width, height)

    def boundingRect(self) -> QRectF:
        return self._bounds

    def paint(self, painter: QPainter, option, widget=None) -> None:
        del option, widget
        scene_font_size, alpha = _watermark_style(painter.worldTransform().m11(), self.base_font_size)
        font = QFont("Segoe UI")
        font.setBold(True)
        font.setPointSizeF(scene_font_size)
        painter.setFont(font)

        painter.setPen(QColor(255, 255, 0, alpha))
        painter.drawText(self._bounds, Qt.AlignmentFlag.AlignCenter, self.name)


class MapView(QGraphicsView):
    def __init__(self, scene: QGraphicsScene, home_rect: QRectF, universe_rect: QRectF):
        super().__init__(scene)
        self.home_rect = home_rect
        self.universe_rect = universe_rect
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setBackgroundBrush(QColor("#02080b"))
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def wheelEvent(self, event) -> None:
        factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2
        current = self.transform().m11()
        target = max(0.12, min(3.0, current * factor))
        if current > 0:
            self.scale(target / current, target / current)

    def home(self) -> None:
        self.fitInView(self.home_rect, Qt.AspectRatioMode.KeepAspectRatio)

    def show_universe(self) -> None:
        self.fitInView(self.universe_rect, Qt.AspectRatioMode.KeepAspectRatio)


class MapWindow(QMainWindow):
    def __init__(self, sde_dir: Path, bridge_file: Path | None, bridge_json: Path | None,
                 show_bridges: bool):
        super().__init__()
        self._show_bridges = show_bridges
        self._show_known_jbs = show_bridges
        self._show_thera_whs = show_bridges
        self._show_turnur_whs = show_bridges
        self.setWindowTitle("SOG System Map")
        self.resize(1280, 820)
        self.setMinimumSize(720, 480)

        systems, edges, center_id, distances, focus_ids, adjacency = load_universe(sde_dir)
        self._gate_adjacency = adjacency
        self._route_items: list[QGraphicsItem] = []
        scene = QGraphicsScene(self)
        scene.setBackgroundBrush(QColor("#02080b"))
        center = systems[center_id]
        focus_span = max(
            max(systems[key].x for key in focus_ids) - min(systems[key].x for key in focus_ids),
            max(systems[key].y for key in focus_ids) - min(systems[key].y for key in focus_ids),
            1.0,
        )
        map_scale = 1200.0 / focus_span
        positions = {
            key: QPointF((system.x - center.x) * map_scale, -(system.y - center.y) * map_scale)
            for key, system in systems.items()
        }
        try:
            live_connections = fetch_hub_connections()
            evescout_error = None
        except Exception as exc:
            live_connections = []
            evescout_error = str(exc)
        wormhole_regions = {
            system.region_id for system in systems.values()
            if system.name.startswith("J") and len(system.name) == 7 and system.name[1:].isdigit()
        }
        # EVE Space is the gate-connected component containing the chosen center, plus the
        # Thera route-display node. Other disconnected systems stay in J-Space.
        space_ids = set(distances)
        thera_id = next((key for key, system in systems.items()
                         if system.name.casefold() == "thera"), None)
        if thera_id is None:
            thera_id = -1
            systems[thera_id] = MapSystem(thera_id, "Thera", 0, 0, None, 0, 0, 0)
        space_ids.add(thera_id)
        jspace_ids = set(systems) - space_ids

        # The pale gray, purple, and red gate lines echo SOG's gate classes.
        gate_pens = {
            "local": QPen(QColor("#505860"), 0.8),
            "constellation": QPen(QColor("#795080"), 1.0),
            "region": QPen(QColor("#b84d65"), 1.2),
        }
        for source, destination, kind in edges:
            if source not in space_ids or destination not in space_ids:
                continue
            a, b = positions[source], positions[destination]
            scene.addLine(a.x(), a.y(), b.x(), b.y(), gate_pens[kind])

        if bridge_json is not None:
            bridge_links = load_bridge_file(bridge_json)
        elif bridge_file is not None and bridge_file.exists():
            dynamic = decode_dynamic_store(bridge_file)
            bridge_links = [
                {"from_system_id": bridge.from_system_id, "to_system_id": bridge.to_system_id, "online": bridge.online}
                for bridge in dynamic.jump_bridges
            ]
        else:
            bridge_links = []
        self._bridge_scene = scene
        self._bridge_positions = positions
        self._bridge_space_ids = space_ids
        self._bridge_links_data = bridge_links
        self._known_jb_items: list[QGraphicsItem] = []
        bridge_count = self._render_known_jump_bridges()

        route_space_ids = set(distances)
        space_xs = [positions[key].x() for key in route_space_ids]
        space_ys = [positions[key].y() for key in route_space_ids]
        map_width = max(space_xs) - min(space_xs)
        thera_position = QPointF(max(space_xs) + max(500.0, map_width * 0.08),
                                 (min(space_ys) + max(space_ys)) / 2)
        positions[thera_id] = thera_position
        self._evescout_scene = scene
        self._evescout_positions = positions
        self._evescout_systems = systems
        self._evescout_space_ids = space_ids
        self._evescout_jspace_ids = jspace_ids
        self._evescout_thera_id = thera_id
        self._evescout_turnur_id = next((key for key, system in systems.items()
                                         if system.name.casefold() == "turnur"), None)
        self._evescout_items: list[QGraphicsItem] = []
        self._evescout_connections = live_connections
        self._replace_evescout_links(live_connections)

        self._system_items: dict[int, list[SystemItem]] = {}
        for system_id, system in systems.items():
            if system_id not in space_ids:
                continue
            distance = distances.get(system_id)
            item = SystemItem(system, positions[system_id], distance, system_id == center_id, center.name)
            scene.addItem(item)
            self._system_items.setdefault(system_id, []).append(item)

        xs = [positions[key].x() for key in space_ids]
        ys = [positions[key].y() for key in space_ids]
        universe_rect = QRectF(
            min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
        ).adjusted(-450, -450, 450, 450)
        universe_rect = universe_rect.united(QRectF(thera_position.x() - 250,
                                                     thera_position.y() - 200, 500, 400))
        scene.setSceneRect(universe_rect)

        focus_points = [positions[key] for key in focus_ids]
        home_rect = QRectF(
            min(p.x() for p in focus_points), min(p.y() for p in focus_points),
            max(p.x() for p in focus_points) - min(p.x() for p in focus_points),
            max(p.y() for p in focus_points) - min(p.y() for p in focus_points),
        ).adjusted(-100, -100, 100, 100)

        region_names: dict[int, str] = {}
        for row in _iter_jsonl(sde_dir / "mapRegions.jsonl"):
            region_id = row.get("_key", row.get("id", row.get("regionID")))
            value = row.get("name", "Unknown")
            if isinstance(region_id, int):
                region_names[region_id] = value.get("en", "Unknown") if isinstance(value, dict) else str(value)

        region_points: dict[int, list[QPointF]] = {}
        for system_id, system in systems.items():
            if system_id not in space_ids:
                continue
            region_points.setdefault(system.region_id, []).append(positions[system_id])
        for region_id, points in region_points.items():
            region_name = region_names.get(region_id)
            if not region_name or region_name == "Unknown":
                continue
            left, right = min(p.x() for p in points), max(p.x() for p in points)
            top, bottom = min(p.y() for p in points), max(p.y() for p in points)
            region_span = max(right - left, bottom - top)
            font_size = max(28, min(82, round(region_span * 0.12)))
            scene.addItem(
                RegionWatermarkItem(
                    region_name,
                    QPointF((left + right) / 2, (top + bottom) / 2),
                    font_size,
                )
            )
        universe_rect = universe_rect.united(scene.itemsBoundingRect()).adjusted(-40, -40, 40, 40)
        scene.setSceneRect(universe_rect)

        jscene = QGraphicsScene(self)
        jscene.setBackgroundBrush(QColor("#02080b"))
        # Treat SDE world coordinates (X,Y,Z) separately from the map's 2D
        # display plane. X/Z best preserves the broad J-space groupings.
        jscale = 1200.0 / max(
            max(systems[key].x for key in jspace_ids) - min(systems[key].x for key in jspace_ids),
            max(systems[key].z for key in jspace_ids) - min(systems[key].z for key in jspace_ids),
            1.0,
        ) if jspace_ids else 1.0
        jcenter_x = sum(systems[key].x for key in jspace_ids) / max(len(jspace_ids), 1)
        jcenter_z = sum(systems[key].z for key in jspace_ids) / max(len(jspace_ids), 1)
        jpositions = {
            key: QPointF((systems[key].x - jcenter_x) * jscale, -(systems[key].z - jcenter_z) * jscale)
            for key in jspace_ids
        }
        # Preserve each J-region's spatial center, but spread its systems in a
        # deterministic grid. This is a display layout, not a replacement for
        # their true world coordinates used by calculations.
        jregions: dict[int, list[int]] = {}
        for key in jspace_ids:
            jregions.setdefault(systems[key].region_id, []).append(key)
        region_layout = []
        for region_id, members in jregions.items():
            members.sort()
            cx = sum(jpositions[key].x() for key in members) / len(members)
            cy = sum(jpositions[key].y() for key in members) / len(members)
            cols = math.ceil(math.sqrt(len(members)))
            spacing = 104.0
            rows = math.ceil(len(members) / cols)
            width, height = cols * spacing, rows * spacing
            region_layout.append((region_id, members, cx, cy, cols, rows, width, height))

        # Place region grids on a non-overlapping shelf layout. The original
        # X/Z centroid sets the region order; grid extents determine spacing.
        shelf_x = 0.0
        shelf_y = 0.0
        shelf_height = 0.0
        region_layout.sort(key=lambda item: (item[3], item[2]))
        max_width = max((item[6] for item in region_layout), default=1.0)
        shelf_width = max(max_width * 3.0, math.sqrt(sum(item[6] * item[7] for item in region_layout)) * 2.2)
        for region_id, members, cx, cy, cols, rows, width, height in region_layout:
            if shelf_x and shelf_x + width > shelf_width:
                shelf_x = 0.0
                shelf_y += shelf_height + 100.0
                shelf_height = 0.0
            target_x, target_y = shelf_x + width / 2, shelf_y + height / 2
            shelf_x += width + 100.0
            shelf_height = max(shelf_height, height)
            for index, key in enumerate(members):
                col, row = index % cols, index // cols
                jpositions[key] = QPointF(
                    target_x + (col - (cols - 1) / 2) * spacing,
                    target_y + (row - (rows - 1) / 2) * spacing,
                )
        jpoints = jpositions
        if jpoints:
            left, right = min(p.x() for p in jpoints.values()), max(p.x() for p in jpoints.values())
            top, bottom = min(p.y() for p in jpoints.values()), max(p.y() for p in jpoints.values())
            jrect = QRectF(left, top, max(right-left, 1), max(bottom-top, 1)).adjusted(-450, -450, 450, 450)
            jscene.setSceneRect(jrect)
            for system_id, system in systems.items():
                if system_id in jspace_ids:
                    item = SystemItem(system, jpositions[system_id], None, False)
                    item._label_side = 4
                    jscene.addItem(item)
                    self._system_items.setdefault(system_id, []).append(item)
            for source, destination, kind in edges:
                if source in jspace_ids and destination in jspace_ids:
                    a, b = jpositions[source], jpositions[destination]
                    jscene.addLine(a.x(), a.y(), b.x(), b.y(), gate_pens[kind])
            jhome_rect = jrect
        else:
            jhome_rect = QRectF(-100, -100, 200, 200)
        jview = MapView(jscene, jhome_rect, jhome_rect)

        view = MapView(scene, home_rect, universe_rect)
        j_positions_by_id = jpositions
        self._search_systems = systems
        self._eve_positions = positions
        self._j_positions = j_positions_by_id
        self._eve_ids = space_ids
        self._j_ids = jspace_ids
        self._map_stack = map_stack = QStackedWidget(self)
        map_stack.addWidget(view)
        map_stack.addWidget(jview)
        self.setCentralWidget(map_stack)
        self._space_views = (view, jview)
        toolbar = QToolBar("Map", self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        toolbar.addWidget(QLabel("  Zoom  "))
        zoom_out = QToolButton()
        zoom_out.setText("−")
        zoom_out.setToolTip("Zoom out")
        zoom_in = QToolButton()
        zoom_in.setText("+")
        zoom_in.setToolTip("Zoom in")
        toolbar.addWidget(zoom_out)
        zoom_combo = QComboBox()
        zoom_combo.setEditable(False)
        zoom_values = [12, 25, 50, 75, 100, 125, 150, 200, 250, 300]
        zoom_combo.addItems([f"{value}%" for value in zoom_values])
        zoom_combo.setCurrentText("100%")
        zoom_combo.setMaximumWidth(85)
        zoom_combo.setToolTip("Select a zoom percentage from 12% to 300%")
        toolbar.addWidget(zoom_combo)
        toolbar.addWidget(zoom_in)
        map_selector = QComboBox()
        map_selector.setEditable(False)
        map_selector.addItems(["EVE Space", "J-Space"])
        map_selector.setToolTip("Select which map to display")
        toolbar.addWidget(map_selector)
        route_button = QToolButton()
        route_button.setText("Route Planner")
        route_button.setToolTip("Plan a stargate route between two systems")
        toolbar.addWidget(route_button)
        search = QLineEdit()
        search.setPlaceholderText("System name")
        search.setClearButtonEnabled(True)
        search.setMaximumWidth(180)
        search.setToolTip("Enter a system name and press Enter to center the map")
        toolbar.addWidget(search)
        universe_button = QToolButton()
        universe_button.setText("Universe")
        universe_button.setToolTip("Fit the complete SDE universe in the map")
        toolbar.addWidget(universe_button)
        refresh_evescout_button = QToolButton()
        refresh_evescout_button.setText("Refresh EvE-Scout")
        refresh_evescout_button.setToolTip("Fetch the latest Thera and Turnur connections")
        toolbar.addWidget(refresh_evescout_button)
        config_button = QToolButton()
        config_button.setText("Configuration")
        config_button.setToolTip("Choose which special link types are displayed")
        config_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        config_menu = QMenu(config_button)
        self._known_jbs_checkbox = self._add_config_checkbox(
            config_menu, "Known JBs", self._show_known_jbs
        )
        self._thera_whs_checkbox = self._add_config_checkbox(
            config_menu, "Thera WHs", self._show_thera_whs
        )
        self._turnur_whs_checkbox = self._add_config_checkbox(
            config_menu, "Turnur WHs", self._show_turnur_whs
        )
        config_button.setMenu(config_menu)
        toolbar.addWidget(config_button)
        toolbar.addSeparator()
        toolbar_spacer = QWidget()
        toolbar_spacer.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        toolbar.addWidget(toolbar_spacer)
        about_button = QToolButton()
        about_button.setText("About")
        about_button.setToolTip("About SOG - Son of Garpa and its data sources")
        toolbar.addWidget(about_button)
        zoom_out.clicked.connect(lambda: self._step_zoom(-1))
        zoom_in.clicked.connect(lambda: self._step_zoom(1))
        view.home()
        universe_button.clicked.connect(view.show_universe)
        refresh_evescout_button.clicked.connect(self._refresh_evescout)
        self._sovereignty_thread: SovereigntyFetchThread | None = None
        self._claims_retry_started_at: float | None = None
        self._names_retry_started_at: float | None = None
        self._sovereignty_claims_timer = QTimer(self)
        self._sovereignty_claims_timer.setSingleShot(True)
        self._sovereignty_claims_timer.timeout.connect(self._refresh_sovereignty)
        self._holder_names_timer = QTimer(self)
        self._holder_names_timer.setSingleShot(True)
        self._holder_names_timer.timeout.connect(self._refresh_sovereignty)
        self._refresh_evescout_button = refresh_evescout_button
        self._evescout_thread: EvEScoutFetchThread | None = None
        map_selector.currentTextChanged.connect(
            lambda selection: map_stack.setCurrentWidget(jview if selection == "J-Space" else view)
        )
        search.returnPressed.connect(lambda: self._find_system(search.text(), map_selector))
        self._map_selector = map_selector
        self._route_dialog = None
        route_button.clicked.connect(self._show_route_planner)
        self._zoom_combo = zoom_combo
        self._zoom_views = (view, jview)
        self._evescout_view = view
        self._evescout_retrieved_at = datetime.now(timezone.utc) if not evescout_error else None
        zoom_combo.currentTextChanged.connect(self._set_zoom_all)
        self._known_jbs_checkbox.toggled.connect(self._config_visibility_changed)
        self._thera_whs_checkbox.toggled.connect(self._config_visibility_changed)
        self._turnur_whs_checkbox.toggled.connect(self._config_visibility_changed)
        about_button.clicked.connect(self._show_about)

        status = QStatusBar(self)
        self._status_base = (
            f"{region_names.get(center.region_id, 'Unknown')} | {len(systems):,} systems | "
            f"{len(edges):,} gate links | {bridge_count:,} jump bridges"
        )
        special_link_status = f"EvE-Scout: {len(live_connections)} live connections"
        if not show_bridges:
            special_link_status += " (links hidden)"
        status.showMessage(
            f"{self._status_base} | {special_link_status} | "
            f"Initial view: {len(focus_ids)} systems within {DEFAULT_FOCUS_JUMPS} jumps of {center.name}"
        )
        if evescout_error:
            status.setToolTip(f"EvE-Scout connections unavailable: {evescout_error}")
        self.setStatusBar(status)
        self._refresh_sovereignty()

    @staticmethod
    def _add_config_checkbox(menu: QMenu, label: str, checked: bool) -> QCheckBox:
        checkbox = QCheckBox(label)
        checkbox.setChecked(checked)
        action = QWidgetAction(menu)
        action.setDefaultWidget(checkbox)
        menu.addAction(action)
        return checkbox

    def _render_known_jump_bridges(self) -> int:
        for item in self._known_jb_items:
            self._bridge_scene.removeItem(item)
        self._known_jb_items.clear()
        if not self._show_known_jbs:
            return 0
        for bridge in self._bridge_links_data:
            source_id = bridge.get("from_system_id")
            destination_id = bridge.get("to_system_id")
            if (not bridge.get("online", True) or source_id not in self._bridge_space_ids
                    or destination_id not in self._bridge_space_ids):
                continue
            item = CurvedLink(
                self._bridge_positions[source_id],
                self._bridge_positions[destination_id],
                QColor("#56d640"),
            )
            self._bridge_scene.addItem(item)
            self._known_jb_items.append(item)
        return len(self._known_jb_items)

    def _config_visibility_changed(self) -> None:
        self._show_known_jbs = self._known_jbs_checkbox.isChecked()
        self._show_thera_whs = self._thera_whs_checkbox.isChecked()
        self._show_turnur_whs = self._turnur_whs_checkbox.isChecked()
        known_count = self._render_known_jump_bridges()
        wormhole_count = self._replace_evescout_links(self._evescout_connections)
        self.statusBar().showMessage(
            f"Link display updated: {known_count} known JBs, {wormhole_count} Thera/Turnur WH links",
            5000,
        )

    def _refresh_sovereignty(self) -> None:
        if self._sovereignty_thread is not None and self._sovereignty_thread.isRunning():
            return
        self.statusBar().showMessage("Fetching sovereignty from CCP ESI…")
        thread = SovereigntyFetchThread(self)
        self._sovereignty_thread = thread
        thread.result_ready.connect(self._on_sovereignty_ready)
        thread.finished.connect(self._on_sovereignty_thread_finished)
        thread.start()

    def _on_sovereignty_ready(self, claims, claims_error, names_error, claims_ttl, names_ttl) -> None:
        for system_id, items in self._system_items.items():
            for item in items:
                item.set_sovereignty(claims.get(system_id))

        if claims_error:
            self._schedule_failed_retry(self._sovereignty_claims_timer, "claims")
        else:
            self._claims_retry_started_at = None
            self._schedule_cache_refresh(self._sovereignty_claims_timer, claims_ttl)
        if names_error:
            self._schedule_failed_retry(self._holder_names_timer, "names")
        else:
            self._names_retry_started_at = None
            self._schedule_cache_refresh(self._holder_names_timer, names_ttl)

        if claims_error or names_error:
            errors = []
            if claims_error:
                errors.append(f"claims: {claims_error}")
            if names_error:
                errors.append(f"holder names: {names_error}")
            self.statusBar().showMessage(
                f"ESI refresh failed; showing last successful data when available ({'; '.join(errors)})",
                10000,
            )
        else:
            self.statusBar().showMessage(f"{self._status_base} | Sovereignty: {len(claims):,} systems updated")

    @staticmethod
    def _schedule_cache_refresh(timer: QTimer, ttl: float | None) -> None:
        if ttl is None:
            timer.stop()
        else:
            timer.start(max(1, int(ttl * 1000)))

    def _schedule_failed_retry(self, timer: QTimer, cache_name: str) -> None:
        attr = "_claims_retry_started_at" if cache_name == "claims" else "_names_retry_started_at"
        started_at = getattr(self, attr)
        now = time.monotonic()
        if started_at is None:
            started_at = now
            setattr(self, attr, started_at)
        remaining = 10 * 60 - (now - started_at)
        if remaining > 0:
            timer.start(min(60_000, max(1, int(remaining * 1000))))
        else:
            timer.stop()

    def _on_sovereignty_thread_finished(self) -> None:
        thread = self._sovereignty_thread
        self._sovereignty_thread = None
        if thread is not None:
            thread.deleteLater()

    def _replace_evescout_links(self, connections) -> int:
        for item in self._evescout_items:
            self._evescout_scene.removeItem(item)
        self._evescout_items.clear()
        shown = 0
        jspace_targets = sorted(
            {
                connection.destination_id
                for connection in connections
                if connection.destination_id in self._evescout_jspace_ids
                and connection.hub.casefold() in {"thera", "turnur"}
                and self._show_hub_links(connection.hub)
            },
            key=lambda system_id: self._evescout_systems[system_id].name.casefold(),
        )
        arc_radius = 700.0
        arc_positions: dict[int, QPointF] = {}
        count = len(jspace_targets)
        for index, system_id in enumerate(jspace_targets):
            angle = math.radians(-70 + 140 * index / max(count - 1, 1))
            if count == 1:
                angle = 0.0
            arc_positions[system_id] = QPointF(
                self._evescout_positions[self._evescout_thera_id].x() + arc_radius * math.cos(angle),
                self._evescout_positions[self._evescout_thera_id].y() + arc_radius * math.sin(angle),
            )
            node = SystemItem(self._evescout_systems[system_id], arc_positions[system_id], None, False)
            node.setToolTip(f"{self._evescout_systems[system_id].name}\nJ-space exit reported by EvE-Scout")
            self._evescout_scene.addItem(node)
            self._evescout_items.append(node)

        for connection in connections:
            destination_id = connection.destination_id
            if (destination_id not in self._evescout_space_ids
                    and destination_id not in self._evescout_jspace_ids):
                continue
            if connection.hub.casefold() == "thera":
                if not self._show_thera_whs:
                    continue
                source_id = self._evescout_thera_id
                source_name = "Thera"
            elif connection.hub.casefold() == "turnur":
                if not self._show_turnur_whs:
                    continue
                source_id = self._evescout_turnur_id
                source_name = "Turnur"
            else:
                continue
            if source_id not in self._evescout_positions:
                continue
            destination = self._evescout_systems[destination_id]
            destination_position = arc_positions.get(destination_id, self._evescout_positions.get(destination_id))
            if destination_position is None:
                continue
            details = [f"EvE-Scout: {source_name} ↔ {destination.name}"]
            if connection.wormhole_type:
                details.append(f"Wormhole: {connection.wormhole_type}")
            if connection.hub_signature or connection.signature:
                details.append(f"Signatures: {connection.hub_signature} / {connection.signature}")
            if connection.expires_at:
                details.append(f"Expires: {connection.expires_at}")
            item = CurvedLink(
                self._evescout_positions[source_id],
                destination_position,
                QColor("#56d640"),
                "\n".join(details),
            )
            self._evescout_scene.addItem(item)
            self._evescout_items.append(item)
            shown += 1
        if hasattr(self, "_evescout_view"):
            bounds = self._evescout_scene.itemsBoundingRect().adjusted(-40, -40, 40, 40)
            self._evescout_scene.setSceneRect(bounds)
            self._evescout_view.universe_rect = bounds
        return shown

    def _refresh_evescout(self) -> None:
        if self._evescout_thread is not None and self._evescout_thread.isRunning():
            return
        self._refresh_evescout_button.setEnabled(False)
        self.statusBar().showMessage("Fetching latest EvE-Scout connections…")
        thread = EvEScoutFetchThread(self)
        self._evescout_thread = thread
        thread.result_ready.connect(self._on_evescout_refresh_finished)
        thread.finished.connect(self._on_evescout_thread_finished)
        thread.start()

    def _show_hub_links(self, hub: str) -> bool:
        if hub.casefold() == "thera":
            return self._show_thera_whs
        if hub.casefold() == "turnur":
            return self._show_turnur_whs
        return False

    def _on_evescout_refresh_finished(self, connections, error) -> None:
        if error:
            self.statusBar().showMessage(f"EvE-Scout refresh failed: {error}", 8000)
            return
        connections, self._evescout_retrieved_at = connections
        self._evescout_connections = connections
        shown = self._replace_evescout_links(connections)
        self.statusBar().showMessage(
            f"{self._status_base} | EvE-Scout: {shown} selected links displayed"
        )

    def _on_evescout_thread_finished(self) -> None:
        self._refresh_evescout_button.setEnabled(True)
        thread = self._evescout_thread
        self._evescout_thread = None
        if thread is not None:
            thread.deleteLater()

    def _set_zoom_all(self, value: str) -> None:
        try:
            percentage = float(value.strip().rstrip("%"))
        except ValueError:
            return
        target = max(12.0, min(300.0, percentage)) / 100
        for view in self._zoom_views:
            current = view.transform().m11()
            if current > 0:
                view.scale(target / current, target / current)
        normalized = f"{target * 100:g}%"
        if self._zoom_combo.currentText() != normalized:
            self._zoom_combo.setCurrentText(normalized)

    def _step_zoom(self, direction: int) -> None:
        current = self._zoom_views[0].transform().m11() * 100
        target = max(12.0, min(300.0, current * (1.25 if direction > 0 else 0.8)))
        self._set_zoom_all(f"{target:g}%")

    def _find_system(self, query: str, map_selector: QComboBox) -> None:
        key = next((key for key, system in self._search_systems.items()
                    if system.name.casefold() == query.strip().casefold()), None)
        if key is None:
            self.statusBar().showMessage(f"System not found: {query.strip()}", 5000)
            return
        is_eve = key in self._eve_ids
        view = self._zoom_views[0 if is_eve else 1]
        selector_text = "EVE Space" if is_eve else "J-Space"
        if map_selector.currentText() != selector_text:
            map_selector.setCurrentText(selector_text)
        point = (self._eve_positions if is_eve else self._j_positions)[key]
        view.centerOn(point)
        if view.transform().m11() < 0.75:
            self._set_zoom_all("75%")
            view.centerOn(point)
        self.statusBar().showMessage(f"Centered on {self._search_systems[key].name}", 4000)

    def _show_route_planner(self) -> None:
        if self._route_dialog is None:
            self._route_dialog = RoutePlannerDialog(self._search_systems, self)
            self._route_dialog.find_button.clicked.connect(self._plan_route)
            self._route_dialog.clear_button.clicked.connect(self._clear_route)
        self._route_dialog.show()
        self._route_dialog.raise_()
        self._route_dialog.activateWindow()

    def _clear_route(self) -> None:
        for item in self._route_items:
            scene = item.scene()
            if scene is not None:
                scene.removeItem(item)
        self._route_items.clear()
        if self._route_dialog is not None:
            self._route_dialog.summary.setText("Route cleared. Enter start and destination systems.")

    def _plan_route(self) -> None:
        dialog = self._route_dialog
        avoid_high, avoid_low, avoid_null = (
            dialog.avoid_high.isChecked(), dialog.avoid_low.isChecked(), dialog.avoid_null.isChecked()
        )
        if avoid_high and avoid_low and avoid_null:
            dialog.summary.setText("You can't get there from here: all security classes are excluded.")
            return
        start_name, end_name = dialog.start.text().strip(), dialog.destination.text().strip()
        names = {system.name.casefold(): system_id for system_id, system in self._search_systems.items()}
        start_id, end_id = names.get(start_name.casefold()), names.get(end_name.casefold())
        waypoint_names = [name.strip() for name in dialog.waypoints.text().split(",") if name.strip()]
        avoid_names = [name.strip() for name in dialog.avoids.text().split(",") if name.strip()]
        waypoint_ids = [names.get(name.casefold()) for name in waypoint_names]
        avoid_ids = {names.get(name.casefold()) for name in avoid_names}
        if start_id is None or end_id is None:
            missing = start_name if start_id is None else end_name
            dialog.summary.setText(f"System not found: {missing}")
            return
        missing_waypoint = next((name for name, system_id in zip(waypoint_names, waypoint_ids) if system_id is None), None)
        if missing_waypoint:
            dialog.summary.setText(f"Waypoint system not found: {missing_waypoint}")
            return
        missing_avoid = next((name for name in avoid_names if names.get(name.casefold()) is None), None)
        if missing_avoid:
            dialog.summary.setText(f"System to avoid not found: {missing_avoid}")
            return
        avoid_ids.discard(None)
        if any(system_id not in self._eve_ids for system_id in [start_id, end_id, *waypoint_ids]):
            dialog.summary.setText("Stargate routes are available between EVE Space systems only.")
            return
        endpoints = [start_id, *waypoint_ids, end_id]
        if any(system_id in avoid_ids for system_id in endpoints):
            dialog.summary.setText("A start, destination, or waypoint is also listed as a system to avoid.")
            return

        def security_blocked(system_id: int) -> bool:
            security = self._search_systems[system_id].security
            if security is None:
                return False
            return (
                (avoid_high and security >= 0.5)
                or (avoid_low and 0.0 < security < 0.5)
                or (avoid_null and security <= 0.0)
            )

        blocked_endpoint = next((system_id for system_id in endpoints if security_blocked(system_id)), None)
        if blocked_endpoint is not None:
            dialog.summary.setText(
                "You can't get there from here. "
                f"Blocking system on the shortest possible path: "
                f"{escape(self._search_systems[blocked_endpoint].name)}."
            )
            return

        def shortest_leg(leg_start: int, leg_end: int, apply_restrictions: bool) -> list[int] | None:
            previous: dict[int, int | None] = {leg_start: None}
            queue = deque([leg_start])
            while queue and leg_end not in previous:
                current = queue.popleft()
                for neighbor in self._gate_adjacency.get(current, ()):
                    if neighbor in previous or neighbor not in self._eve_ids:
                        continue
                    if apply_restrictions and (neighbor in avoid_ids or security_blocked(neighbor)):
                        continue
                    previous[neighbor] = current
                    queue.append(neighbor)
            if leg_end not in previous:
                return None
            leg_path = []
            cursor = leg_end
            while cursor is not None:
                leg_path.append(cursor)
                cursor = previous[cursor]
            leg_path.reverse()
            return leg_path

        path = [start_id]
        for leg_start, leg_end in zip(endpoints, endpoints[1:]):
            leg_path = shortest_leg(leg_start, leg_end, True)
            if leg_path is None:
                unrestricted_path = shortest_leg(leg_start, leg_end, False)
                blocker_id = next(
                    (system_id for system_id in (unrestricted_path or [])
                     if system_id in avoid_ids or security_blocked(system_id)),
                    None,
                )
                blocker = (
                    f" Blocking system on the shortest possible path: "
                    f"{escape(self._search_systems[blocker_id].name)}."
                    if blocker_id is not None
                    else " No connecting stargate path exists."
                )
                dialog.summary.setText(
                    "You can't get there from here."
                    f"{blocker}"
                )
                return
            path.extend(leg_path[1:])
        self._clear_route()
        pen = QPen(QColor("#ffffff"), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        pen.setCosmetic(True)
        route_scene = self._evescout_scene
        for source, destination in zip(path, path[1:]):
            a, b = self._eve_positions[source], self._eve_positions[destination]
            item = route_scene.addLine(a.x(), a.y(), b.x(), b.y(), pen)
            item.setZValue(6)
            self._route_items.append(item)
        self._map_selector.setCurrentText("EVE Space")
        self._zoom_views[0].centerOn(self._eve_positions[end_id])
        route_names = []
        for system_id in path:
            system = self._search_systems[system_id]
            name = escape(system.name)
            security = system.security
            if security is not None and security <= 0.0:
                name = f'<span style="color:#e53935">{name}</span>'
            elif security is not None and security < 0.5:
                name = f'<span style="color:#f39c12">{name}</span>'
            route_names.append(name)
        route_text = " &rarr; ".join(route_names)
        dialog.summary.setText(
            f"{escape(self._search_systems[start_id].name)} &rarr; "
            f"{escape(self._search_systems[end_id].name)}<br>"
            f"{len(path) - 1} gate jumps &middot; {len(path)} systems<br>{route_text}"
        )
        self.statusBar().showMessage(f"Route: {len(path) - 1} jumps from {start_name} to {end_name}", 5000)

    def _show_about(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(f"About {PROGRAM_NAME}")
        dialog.setMinimumWidth(460)
        layout = QVBoxLayout(dialog)
        title = QLabel(f"<h2>{PROGRAM_NAME}</h2><p>Version: {PROGRAM_VERSION}</p>")
        title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(title)
        layout.addSpacing(8)

        legal_notice = QLabel(
            'SOG-Map is an independent, third-party utility for EVE Online players. It is not affiliated with, endorsed by, or sponsored by CCP hf. or Fenris Creations.<br><br>'
            '&copy; 2014 CCP hf. All rights reserved. &quot;EVE&quot;, &quot;EVE Online&quot;, &quot;CCP&quot;, and all related logos and images are trademarks or registered trademarks of CCP hf.'
        )
        legal_notice.setWordWrap(True)
        layout.addWidget(legal_notice)
        layout.addSpacing(8)
        layout.addWidget(QLabel("Data sources:"))
        claims_expiry = sovereignty_claims_expires_at()
        names_expiry = holder_names_expires_at()
        claims_expiry_text = (
            f"Sovereignty claims: {claims_expiry.astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')} (local time)"
            if claims_expiry else "Sovereignty claims expiry: unavailable."
        )
        names_expiry_text = (
            f"Holder names: {names_expiry.astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')} (local time)"
            if names_expiry else "Holder names expiry: unavailable."
        )
        sources = QLabel(
            "EVE Online Static Data Export (SDE), including the enhanced JSONL dataset.\n"
            "SDE build 3772124 (release 20261202T110648Z).\n\n"
            "CCP ESI Sovereignty Systems: current alliance, faction, and unclaimed system claims.\n"
            "Effective local cache expiry (ESI Expires plus 3–5 minutes; 30 minutes after retrieval if absent):\n"
            f"{claims_expiry_text}\n"
            f"{names_expiry_text}\n\n"
            "EvE-Scout / Signal Cartel: community-reported Thera and Turnur wormhole connections.\n"
            +
            (
                f"Retrieved: {self._evescout_retrieved_at.astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')} "
                "(local time)"
                if self._evescout_retrieved_at
                else "EvE-Scout data retrieval time: unavailable."
            )
        )
        sources.setWordWrap(True)
        layout.addWidget(sources)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        buttons.clicked.connect(dialog.accept)
        layout.addWidget(buttons)
        dialog.exec()


def main() -> int:
    parser = argparse.ArgumentParser(
        description=f"Display the full EVE universe map, initially centered on {UNIVERSE_CENTER_SYSTEM}."
    )
    parser.add_argument("--sde-dir", type=Path, default=None, help="SDE JSONL directory (defaults to the enhanced bundle).")
    parser.add_argument("--dynamic-pbuf", type=Path, default=resolve_default_dynamic_store_path())
    parser.add_argument("--bridge-json", type=Path, help="Use bridges from a wiki-import JSON file instead of the pbuf.")
    parser.add_argument(
        "--no-bridges", action="store_true",
        help="Start with Known JBs, Thera WHs, and Turnur WHs unchecked.",
    )
    args = parser.parse_args()
    bundle_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    sde_dir = args.sde_dir or bundle_root / "eve-online-static-data-3772124-jsonl"
    if not (sde_dir / "mapSolarSystems.jsonl").exists():
        parser.error(f"mapSolarSystems.jsonl not found in {sde_dir}")

    app = QApplication(sys.argv[:1])
    try:
        window = MapWindow(sde_dir, args.dynamic_pbuf, args.bridge_json, not args.no_bridges)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        QMessageBox.critical(None, "Could not load map data", str(error))
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
