#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import base64
import argparse
import json
import os
import sys
import struct
from typing import Any, Iterable


WIRE_VARINT = 0
WIRE_FIXED64 = 1
WIRE_LENGTH_DELIMITED = 2
WIRE_START_GROUP = 3
WIRE_END_GROUP = 4
WIRE_FIXED32 = 5

WIRE_NAMES = {
    WIRE_VARINT: "varint",
    WIRE_FIXED64: "fixed64",
    WIRE_LENGTH_DELIMITED: "length_delimited",
    WIRE_START_GROUP: "start_group",
    WIRE_END_GROUP: "end_group",
    WIRE_FIXED32: "fixed32",
}


@dataclass(slots=True)
class WireField:
    field_number: int
    wire_type: int
    raw: bytes
    value: Any
    message: "DecodedMessage | None" = None

    @property
    def wire_name(self) -> str:
        return WIRE_NAMES.get(self.wire_type, f"wire_{self.wire_type}")


@dataclass(slots=True)
class DecodedMessage:
    fields: dict[int, list[WireField]] = field(default_factory=dict)

    def iter_fields(self) -> Iterable[WireField]:
        for field_number in sorted(self.fields):
            yield from self.fields[field_number]

    def to_builtin(self) -> dict[str, Any]:
        return {
            "fields": {
                str(field_number): [field_to_builtin(field) for field in values]
                for field_number, values in sorted(self.fields.items())
            }
        }

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_builtin(), indent=indent, sort_keys=True)


def _read_varint(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while True:
        if offset >= len(data):
            raise ValueError("Unexpected end of input while reading varint.")
        byte = data[offset]
        offset += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, offset
        shift += 7
        if shift >= 64:
            raise ValueError("Varint is too long.")


def _read_fixed32(data: bytes, offset: int) -> tuple[int, int]:
    end = offset + 4
    if end > len(data):
        raise ValueError("Unexpected end of input while reading fixed32.")
    return int.from_bytes(data[offset:end], "little", signed=False), end


def _read_fixed64(data: bytes, offset: int) -> tuple[int, int]:
    end = offset + 8
    if end > len(data):
        raise ValueError("Unexpected end of input while reading fixed64.")
    return int.from_bytes(data[offset:end], "little", signed=False), end


def _looks_like_text(blob: bytes) -> bool:
    if not blob:
        return False
    try:
        text = blob.decode("utf-8")
    except UnicodeDecodeError:
        return False
    if not text:
        return False
    printable = sum(ch.isprintable() for ch in text)
    return printable / len(text) >= 0.85


def _decode_length_delimited(blob: bytes, *, max_depth: int) -> tuple[Any, DecodedMessage | None]:
    if max_depth > 0:
        try:
            nested = decode_pbuf_bytes(blob, max_depth=max_depth - 1)
        except ValueError:
            nested = None
        else:
            if nested.fields:
                return nested, nested

    if _looks_like_text(blob):
        return blob.decode("utf-8"), None

    return blob, None


def decode_pbuf_bytes(data: bytes, *, max_depth: int = 32) -> DecodedMessage:
    message = DecodedMessage()
    offset = 0
    while offset < len(data):
        key, offset = _read_varint(data, offset)
        field_number = key >> 3
        wire_type = key & 0x07
        if field_number <= 0:
            raise ValueError(f"Invalid field number {field_number}.")

        if wire_type == WIRE_VARINT:
            start = offset
            value, offset = _read_varint(data, offset)
            raw = data[start:offset]
            field = WireField(field_number, wire_type, raw, value)
        elif wire_type == WIRE_FIXED64:
            start = offset
            value, offset = _read_fixed64(data, offset)
            raw = data[start:offset]
            field = WireField(field_number, wire_type, raw, value)
        elif wire_type == WIRE_LENGTH_DELIMITED:
            length, offset = _read_varint(data, offset)
            end = offset + length
            if end > len(data):
                raise ValueError("Length-delimited field exceeds input size.")
            raw = data[offset:end]
            value, nested = _decode_length_delimited(raw, max_depth=max_depth)
            field = WireField(field_number, wire_type, raw, value, nested)
            offset = end
        elif wire_type == WIRE_FIXED32:
            start = offset
            value, offset = _read_fixed32(data, offset)
            raw = data[start:offset]
            field = WireField(field_number, wire_type, raw, value)
        elif wire_type == WIRE_START_GROUP:
            raise ValueError("Group wire types are not supported.")
        elif wire_type == WIRE_END_GROUP:
            raise ValueError("Unexpected end-group wire type.")
        else:
            raise ValueError(f"Unknown wire type {wire_type}.")

        message.fields.setdefault(field_number, []).append(field)

    return message


def decode_pbuf_file(path: Path | str, *, max_depth: int = 32) -> DecodedMessage:
    return decode_pbuf_bytes(Path(path).read_bytes(), max_depth=max_depth)


def field_to_builtin(field: WireField) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "wire_type": field.wire_name,
        "raw_base64": base64.b64encode(field.raw).decode("ascii"),
    }
    if isinstance(field.value, DecodedMessage):
        payload["message"] = field.value.to_builtin()
    elif isinstance(field.value, bytes):
        payload["bytes_base64"] = base64.b64encode(field.value).decode("ascii")
    else:
        payload["value"] = field.value
    return payload


def dump_pbuf_file(path: Path | str, *, indent: int = 2) -> str:
    return decode_pbuf_file(path).to_json(indent=indent)


def load_static_store(path: Path | str) -> DecodedMessage:
    return decode_pbuf_file(path)


def load_dynamic_store(path: Path | str):
    return decode_dynamic_store(path)


def resolve_default_dynamic_store_path() -> Path:
    """Return the default dynamic pbuf path under the current user profile."""

    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "GTS" / "dynamic_testing.pbuf"
    return Path.home() / "AppData" / "Roaming" / "GTS" / "dynamic_testing.pbuf"


def _message_scalar(message: DecodedMessage, field_number: int, default: Any = None) -> Any:
    value = _first_value(message, field_number)
    return default if value is None else value


def _message_text(message: DecodedMessage, field_number: int, default: str = "") -> str:
    value = _first_value(message, field_number)
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return default
    if value is None:
        return default
    return str(value)


def _message_float(message: DecodedMessage, field_number: int, default: float = 0.0) -> float:
    field = next(iter(message.fields.get(field_number, [])), None)
    if field is None:
        return default
    if field.wire_type == WIRE_FIXED32:
        return struct.unpack("<f", field.raw)[0]
    value = field.value
    if isinstance(value, float):
        return value
    if isinstance(value, int):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_signed_64(value: int) -> int:
    return value - (1 << 64) if value >= (1 << 63) else value


def _decode_wormhole(message: DecodedMessage):
    from gts.models.dynamic import Wormhole

    return Wormhole(
        decay_state=int(_message_scalar(message, 1, 0)),
        mass_state=int(_message_scalar(message, 2, 0)),
        from_anomaly=_message_text(message, 3),
        to_anomaly=_message_text(message, 4),
        sig=_message_text(message, 5),
        lastseen=_message_scalar(message, 6),
        expiry_deadline=_message_scalar(message, 7),
        source=int(_message_scalar(message, 8, 0)),
    )


def _decode_jumpbridge_pos(message: DecodedMessage):
    from gts.models.dynamic import JumpBridgePos

    return JumpBridgePos(
        planet=int(_message_scalar(message, 1, 0)),
        moon=int(_message_scalar(message, 2, 0)),
    )


def _decode_jumpbridge(message: DecodedMessage):
    from gts.models.dynamic import JumpBridge

    subtype = _first_message(message, 11) or DecodedMessage()
    bridge_line = _message_scalar(subtype, 4, 0)
    if isinstance(bridge_line, int):
        bridge_line = _as_signed_64(bridge_line)
    return JumpBridge(
        from_system_id=int(_message_scalar(message, 1, 0)),
        to_system_id=int(_message_scalar(message, 2, 0)),
        online=bool(_message_scalar(subtype, 1, True)),
        base=_decode_jumpbridge_pos(_first_message(subtype, 2) or DecodedMessage()),
        destination=_decode_jumpbridge_pos(_first_message(subtype, 3) or DecodedMessage()),
        bridge_line=int(bridge_line or 0),
        corporation=_message_text(subtype, 5),
        friendly=bool(_message_scalar(subtype, 6, False)),
        source=int(_message_scalar(subtype, 7, 0)),
    )


def _decode_standing(message: DecodedMessage):
    from gts.models.dynamic import Standing

    return Standing(
        contact_id=int(_message_scalar(message, 1, 0)),
        contact_name=_message_text(message, 2),
        value=float(_message_scalar(message, 3, 0.0)),
        prio_index=int(_message_scalar(message, 4, 0)),
    )


def _decode_cyno_beacon(message: DecodedMessage):
    from gts.models.dynamic import CynoBeacon

    return CynoBeacon(
        system_id=int(_message_scalar(message, 1, -1)),
        note=_message_text(message, 2),
    )


def _decode_pilot(message: DecodedMessage):
    from gts.models.dynamic import Pilot

    return Pilot(
        name=_message_text(message, 1),
        jdc=int(_message_scalar(message, 2, 0)),
        jfc=int(_message_scalar(message, 3, 0)),
        jf=int(_message_scalar(message, 4, 0)),
    )


def _decode_edge_weights(message: DecodedMessage):
    from gts.models.dynamic import EdgeWeights

    # The live settings file stores EdgeWeights with the preset name at field 13
    # and the numeric weight values in the surrounding scalar fields.
    name = _message_text(message, 13, "")
    if not name:
        name = _message_text(message, 1, "Default")
    return EdgeWeights(
        name=name,
        gate_bridge=int(_message_scalar(message, 1, 4)),
        gate_default=int(_message_scalar(message, 2, 5)),
        jump_bridge=int(_message_scalar(message, 3, 20)),
        jump_default=int(_message_scalar(message, 4, 8)),
        jump_beacon=int(_message_scalar(message, 5, 6)),
        jump_station=int(_message_scalar(message, 6, 7)),
        jump_char=int(_message_scalar(message, 7, 7)),
        jump_high=int(_message_scalar(message, 8, 200)),
        jump_citadel=int(_message_scalar(message, 9, 4)),
        jump_station_beacon=int(_message_scalar(message, 10, 6)),
        pod_threshold=int(_message_scalar(message, 11, 10)),
        pod_weight=_message_float(message, 12, 8.0),
        kill_threshold=int(_message_scalar(message, 14, 10)),
        kill_weight=_message_float(message, 15, 5.0),
        standing_bad=int(_message_scalar(message, 16, 40)),
        standing_neut=int(_message_scalar(message, 17, 20)),
        standing_terrible=int(_message_scalar(message, 18, 60)),
        wormhole=int(_message_scalar(message, 19, 10)),
    )


def _decode_waypoint(message: DecodedMessage):
    from gts.models.dynamic import JumpType, Waypoint

    forced = _message_scalar(message, 2, 0)
    if isinstance(forced, int):
        try:
            forced = JumpType(forced)
        except ValueError:
            forced = JumpType.NONE
    return Waypoint(
        system=_message_scalar(message, 1),
        forced_jump_type=forced if isinstance(forced, JumpType) else JumpType.NONE,
        wait_time=int(_message_scalar(message, 3, 0)),
    )


def _decode_route_parameters(message: DecodedMessage):
    from gts.models.dynamic import RouteParameters, RouteOption

    routing = _message_scalar(message, 1, 0)
    if isinstance(routing, int):
        try:
            routing = RouteOption(routing)
        except ValueError:
            routing = RouteOption.NONE
    return RouteParameters(
        routing_option=routing if isinstance(routing, RouteOption) else RouteOption.NONE,
        max_fatigue=int(_message_scalar(message, 2, 0)),
        avoid_systems=[int(_message_scalar(x.value, 1, 0)) for x in message.fields.get(3, []) if isinstance(x.value, DecodedMessage)],
        way_points=[_decode_waypoint(x.value) for x in message.fields.get(4, []) if isinstance(x.value, DecodedMessage)],
        alt_system_set={int(_message_scalar(x.value, 1, 0)) for x in message.fields.get(5, []) if isinstance(x.value, DecodedMessage)},
        ship=_first_message(message, 6) or _first_value(message, 6),
        edge_weight_set=_decode_edge_weights(_first_message(message, 7) or DecodedMessage()) if _first_message(message, 7) else None,
        pilot=_message_text(message, 8),
        wait_weight=int(_message_scalar(message, 9, 0)),
    )


def _decode_saved_route(message: DecodedMessage):
    from gts.models.dynamic import SavedRoute

    return SavedRoute(
        start=_message_scalar(message, 1),
        end=_message_scalar(message, 2),
        favourite=bool(_message_scalar(message, 3, False)),
        time=_message_scalar(message, 4),
        route_parameters=_decode_route_parameters(_first_message(message, 5) or DecodedMessage()) if _first_message(message, 5) else _decode_route_parameters(DecodedMessage()),
    )


def _decode_dynamic_user_data(message: DecodedMessage):
    from gts.models.dynamic import DynamicUserData

    user_data = DynamicUserData()
    user_data.ship_variants = {
        _message_text(entry.value, 1): (_first_message(entry.value, 2) or entry.value)
        for entry in message.fields.get(1, [])
        if isinstance(entry.value, DecodedMessage)
    }
    user_data.edge_weight_sets = {
        _message_text(entry.value, 1): _decode_edge_weights(_first_message(entry.value, 2) or DecodedMessage()) if _first_message(entry.value, 2) else _decode_edge_weights(entry.value)
        for entry in message.fields.get(3, [])
        if isinstance(entry.value, DecodedMessage)
    }
    user_data.fleet_filter_presets = [
        {
            "name": _message_text(entry.value, 1),
            "filter": _message_text(entry.value, 2),
            "group_by": _message_text(entry.value, 3),
            "highlight": _message_text(entry.value, 4),
            "options": _message_scalar(entry.value, 5),
        }
        for entry in message.fields.get(4, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    user_data.pilots = {
        _message_text(entry.value, 1): _decode_pilot(_first_message(entry.value, 2) or DecodedMessage())
        for entry in message.fields.get(6, [])
        if isinstance(entry.value, DecodedMessage)
    }
    user_data.saved_routes = [
        _decode_saved_route(entry.value)
        for entry in message.fields.get(7, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    user_data.characters = [
        entry.value
        for entry in message.fields.get(8, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    user_data.standing_sources = [
        {
            "enabled": bool(_message_scalar(entry.value, 2, False)),
            "name": _message_text(entry.value, 3),
            "url": _message_text(entry.value, 4),
        }
        for entry in message.fields.get(9, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    user_data.standings_prio_method = _message_scalar(message, 10)
    return user_data


def _decode_citadel(message: DecodedMessage):
    from gts.models.dynamic import Citadel

    services_msg = _first_message(message, 4)
    services = set()
    if services_msg is not None:
        for field in services_msg.iter_fields():
            if isinstance(field.value, str):
                services.add(field.value)
    return Citadel(
        system=_message_scalar(message, 1),
        corporation=_message_text(message, 2),
        type=_message_text(message, 3),
        services=services,
        name=_message_text(message, 6),
        data_source=int(_message_scalar(message, 7, 0)),
        comment=_message_text(message, 8),
        structure_id=_message_scalar(message, 9),
    )


def _decode_plugin_data(message: DecodedMessage) -> dict[str, str]:
    result: dict[str, str] = {}
    for entry in message.iter_fields():
        if not isinstance(entry.value, DecodedMessage):
            continue
        key = _message_text(entry.value, 1)
        value = _first_value(entry.value, 2)
        if isinstance(value, bytes):
            try:
                result[key] = value.decode("utf-8")
            except UnicodeDecodeError:
                result[key] = ""
        elif value is None:
            result[key] = ""
        else:
            result[key] = str(value)
    return result


def _decode_esi_types(messages: Iterable[Any]) -> dict[int, dict[str, Any]]:
    result: dict[int, dict[str, Any]] = {}
    for entry in messages:
        if not isinstance(entry.value, DecodedMessage):
            continue
        type_id = int(_message_scalar(entry.value, 1, 0))
        detail = _first_message(entry.value, 2)
        if detail is None:
            result[type_id] = {"id": type_id}
            continue
        result[type_id] = {
            "id": type_id,
            "category": _message_text(detail, 1),
            "name": _message_text(detail, 3),
        }
    return result


def decode_dynamic_store(path: Path | str):
    from gts.models.dynamic import DynamicStore, set_active_dynamic_store

    root = decode_pbuf_file(path)
    store = DynamicStore()

    store.jump_bridges = [
        _decode_jumpbridge(entry.value)
        for entry in root.fields.get(1, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    store.wormholes = [
        entry.value
        for entry in root.fields.get(2, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    store.standings = [
        _decode_standing(entry.value)
        for entry in root.fields.get(3, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    store.cyno_beacons = {
        beacon.system_id: beacon
        for beacon in (
            _decode_cyno_beacon(entry.value)
            for entry in root.fields.get(11, [])
            if isinstance(entry.value, DecodedMessage)
        )
    }
    store.offices = [
        entry.value
        for entry in root.fields.get(4, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    store.api_data = _first_message(root, 5) or _first_value(root, 5)
    store.used_wiki = bool(_message_scalar(root, 6, False))
    store.checked_version = bool(_message_scalar(root, 7, False))
    store.last_version_check = _message_scalar(root, 8)
    store.last_bridge_update = _message_scalar(root, 9)
    store.serialized_incursions = [
        entry.value
        for entry in root.fields.get(10, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    store.serialized_beacons = [
        entry.value
        for entry in root.fields.get(11, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    store.serialized_jammers = [
        entry.value
        for entry in root.fields.get(12, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    store.citadels = [
        _decode_citadel(entry.value)
        for entry in root.fields.get(13, [])
        if isinstance(entry.value, DecodedMessage)
    ]
    store.esi_types = _decode_esi_types(root.fields.get(14, []))
    store.gice_refresh_token = str(_first_value(root, 15) or "")
    store.plugin_data = _decode_plugin_data(_first_message(root, 16) or DecodedMessage())
    set_active_dynamic_store(store)

    return store


def _first_value(message: DecodedMessage, field_number: int) -> Any | None:
    values = message.fields.get(field_number)
    if not values:
        return None
    return values[0].value


def _first_message(message: DecodedMessage, field_number: int) -> DecodedMessage | None:
    values = message.fields.get(field_number)
    if not values:
        return None
    value = values[0].value
    return value if isinstance(value, DecodedMessage) else None


def _decode_int_list(message: DecodedMessage, field_number: int) -> list[int]:
    result: list[int] = []
    for field in message.fields.get(field_number, []):
        if isinstance(field.value, int):
            result.append(field.value)
    return result


def decode_user_settings(path: Path | str):
    from gts.models.settings import (
        ApplicationState,
        MapColorScheme,
        UserSettings,
        ViewportSettings,
    )

    root = decode_pbuf_file(path)

    settings = UserSettings()

    for entry in root.fields.get(1, []):
        if not isinstance(entry.value, DecodedMessage):
            continue
        name = _first_value(entry.value, 1)
        colors_msg = _first_message(entry.value, 2)
        scheme = MapColorScheme(name=str(name or ""))
        if colors_msg is not None:
            colors = _decode_int_list(colors_msg, 2)
            fields = [
                "background_color",
                "system_text_color",
                "cyno_beacon_color",
                "gate_generic_color",
                "gate_constellation_color",
                "jump_bridge_route_color",
                "gate_region_color",
                "gate_route_color",
                "jump_route_color",
                "high_sec_detail_color",
                "low_sec_detail_color",
                "null_sec_detail_color",
                "minimap_background_color",
                "minimap_border_color",
                "minimap_focus_background_color",
                "minimap_focus_outline_color",
                "wormhole_color",
            ]
            for attr, value in zip(fields, colors, strict=False):
                setattr(scheme, attr, value)
        settings.user_map_color_schemes[scheme.name] = scheme

    for entry in root.fields.get(2, []):
        if not isinstance(entry.value, DecodedMessage):
            continue
        name = _first_value(entry.value, 1)
        style_msg = _first_message(entry.value, 2)
        style = ViewportSettings(name=str(name or ""))
        if style_msg is not None:
            style.map_label_font_family = str(_first_value(style_msg, 4) or "")
            style.system_label_font_family = str(_first_value(style_msg, 7) or "")
            style.detail_text_font_family = str(_first_value(style_msg, 13) or "")
            style.custom_detail_format = str(_first_value(style_msg, 36) or "")
        settings.user_viewport_styles[style.name] = style

    app_state_msg = _first_message(root, 3)
    if app_state_msg is not None:
        app_state = ApplicationState()
        app_state.mjp_state = _first_message(app_state_msg, 1) or app_state.mjp_state
        app_state.mw_state = _first_message(app_state_msg, 2) or app_state.mw_state
        app_state.rp_state = _first_message(app_state_msg, 3) or app_state.rp_state
        app_state.tab_state = _first_message(app_state_msg, 4) or app_state.tab_state
        app_state.igb_state = _first_message(app_state_msg, 5) or app_state.igb_state
        app_state.floating_windows = []
        settings.app_state = app_state

    settings.active_map_color_scheme = str(_first_value(root, 11) or "")
    settings.active_viewport_style = str(_first_value(root, 12) or "")

    user_data_msg = _first_message(root, 15)
    if user_data_msg is not None:
        settings.user_data = _decode_dynamic_user_data(user_data_msg)

    user_settings_mask = _first_value(root, 16)
    if isinstance(user_settings_mask, int):
        settings.user_settings = user_settings_mask

    fleet_color = _first_value(root, 17)
    if isinstance(fleet_color, int):
        settings.default_fleet_color = fleet_color

    return settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dump a SOG .pbuf file as JSON-like wire data.")
    parser.add_argument("path", type=Path)
    parser.add_argument("--indent", type=int, default=2)
    parser.add_argument("--max-depth", type=int, default=32)
    args = parser.parse_args(argv)
    message = decode_pbuf_file(args.path, max_depth=args.max_depth)
    sys.stdout.write(message.to_json(indent=args.indent))
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
