"""
Fetch and normalize jump-bridge tables from the Goonswarm wiki.
This is a Goonswarm specific webpage scrape and you must be logged into
and authenticated with the Goonswarm wiki before running this script.

Run from the project folder with::

    python -m gts.persistence.bridge_wiki

This creates ``jump_bridges_wiki.json`` using the newest bundled SDE. Load the
output into the map with::

    python .\\gts\\ui\\map_demo.py --bridge-json .\\jump_bridges_wiki.json

Use ``python -m gts.persistence.bridge_wiki --help`` to choose a different wiki
URL, SDE directory, or output path.
"""

#  **Copyright © 2026 Scott Cothrell.**
#  You are free to use, copy, modify, and distribute this software.
#  Please retain this notice in copies or substantial portions.
#  Acknowledgment of its use and attribution to this project are appreciated but not required.

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen


DEFAULT_URL = "https://wiki.goonswarm.org/w/Alliance:Stargate"
SDE_SYSTEMS_FILENAME = "mapSolarSystems.jsonl"


def _default_sde_dir() -> Path:
    data_root = Path(__file__).resolve().parents[1]
    candidates = [
        path for path in data_root.glob("eve-online-static-data-*-jsonl")
        if (path / SDE_SYSTEMS_FILENAME).is_file()
    ]
    return max(candidates, key=lambda path: path.name) if candidates else data_root


class _TableParser(HTMLParser):
    """Collect simple HTML tables, preserving both cell text and link text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[dict[str, Any]]]] = []
        self._table: list[list[dict[str, Any]]] | None = None
        self._row: list[dict[str, Any]] | None = None
        self._cell: dict[str, Any] | None = None
        self._link_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        del attrs
        tag = tag.lower()
        if tag == "table":
            if self._table is None:
                self._table = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in {"td", "th"} and self._row is not None:
            self._cell = {"kind": tag, "text": [], "links": [], "link_text": []}
        elif tag == "a" and self._cell is not None:
            self._link_depth += 1
            self._cell["links"].append([])

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "a" and self._link_depth:
            self._link_depth -= 1
        elif tag in {"td", "th"} and self._cell is not None and self._row is not None:
            self._cell["text"] = " ".join(self._cell["text"]).strip()
            self._cell["link_text"] = [" ".join(link).strip() for link in self._cell["links"]]
            self._cell.pop("links")
            self._row.append(self._cell)
            self._cell = None
        elif tag == "tr" and self._row is not None and self._table is not None:
            if self._row:
                self._table.append(self._row)
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            value = " ".join(data.split())
            if value:
                self._cell["text"].append(value)
                if self._link_depth and self._cell["links"]:
                    self._cell["links"][-1].append(value)


def _system_names(sde_dir: Path) -> dict[str, tuple[int, str]]:
    path = sde_dir / SDE_SYSTEMS_FILENAME
    names: dict[str, tuple[int, str]] = {}
    with path.open("r", encoding="utf-8") as source:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            # Current SDE JSONL uses named table keys; retain support for older bundles.
            system_id = row.get("solarSystemID", row.get("_key", row.get("id")))
            name = row.get("name", "")
            if isinstance(name, dict):
                name = name.get("en", "")
            if isinstance(system_id, int) and isinstance(name, str) and name:
                names[name.casefold()] = (system_id, name)
    return names


def _cell_matches(cell: dict[str, Any], names: dict[str, tuple[int, str]]) -> set[int]:
    candidates = [cell.get("text", ""), *cell.get("link_text", [])]
    matches: set[int] = set()
    for candidate in candidates:
        normalized = re.sub(r"\s+", " ", candidate).strip().casefold()
        variants = (normalized, normalized.split("@", 1)[0].strip())
        for variant in variants:
            if variant in names:
                matches.add(names[variant][0])
    return matches


def _header_index(header: list[dict[str, Any]], aliases: set[str]) -> int | None:
    for index, cell in enumerate(header):
        text = re.sub(r"[^a-z0-9]+", " ", cell.get("text", "").casefold()).strip()
        if text in aliases:
            return index
    return None


def _header_indices(header: list[dict[str, Any]], alias: str) -> list[int]:
    return [
        index for index, cell in enumerate(header)
        if re.sub(r"[^a-z0-9]+", " ", cell.get("text", "").casefold()).strip() == alias
    ]


def extract_bridges(html: str, names: dict[str, tuple[int, str]]) -> list[dict[str, Any]]:
    """Extract source/destination system pairs from HTML tables.

    Tables with recognizable source/destination headers are preferred. For
    headerless tables, a row is accepted only when exactly two distinct SDE
    systems appear in its cells.
    """
    parser = _TableParser()
    parser.feed(html)
    pairs: dict[tuple[int, int], dict[str, Any]] = {}
    source_aliases = {"from", "source", "origin", "from system", "source system", "system a", "system 1"}
    target_aliases = {"to", "destination", "target", "to system", "destination system", "system b", "system 2"}

    for table in parser.tables:
        header = next((row for row in table if row and all(cell["kind"] == "th" for cell in row)), None)
        source_column = _header_index(header, source_aliases) if header else None
        target_column = _header_index(header, target_aliases) if header else None
        pos_columns = _header_indices(header, "system pos") if header else []
        if source_column is None and target_column is None and len(pos_columns) >= 2:
            source_column, target_column = pos_columns[:2]
        status_column = _header_index(header, {"status"}) if header else None
        owner_column = _header_index(header, {"owner"}) if header else None
        distance_column = _header_index(header, {"dist ly", "distance ly"}) if header else None
        route_column = _header_index(header, {"route"}) if header else None
        friendly_column = _header_index(header, {"friendly"}) if header else None
        for row in table:
            if row is header:
                continue
            pair: tuple[int, int] | None = None
            if source_column is not None and target_column is not None:
                if max(source_column, target_column) < len(row):
                    source_ids = _cell_matches(row[source_column], names)
                    target_ids = _cell_matches(row[target_column], names)
                    if len(source_ids) == len(target_ids) == 1:
                        pair = (next(iter(source_ids)), next(iter(target_ids)))
            else:
                ids = set().union(*(_cell_matches(cell, names) for cell in row))
                if len(ids) == 2:
                    pair = tuple(sorted(ids))
            if pair is None or pair[0] == pair[1]:
                continue
            left, right = sorted(pair)
            status = row[status_column].get("text", "").strip().casefold() if status_column is not None and status_column < len(row) else "online"
            friendly_text = row[friendly_column].get("text", "").strip().casefold() if friendly_column is not None and friendly_column < len(row) else ""
            owner = row[owner_column].get("text", "").strip() if owner_column is not None and owner_column < len(row) else ""
            route = row[route_column].get("text", "").strip() if route_column is not None and route_column < len(row) else ""
            distance_text = row[distance_column].get("text", "").strip() if distance_column is not None and distance_column < len(row) else ""
            try:
                distance_ly = float(distance_text)
            except ValueError:
                distance_ly = None
            pairs[(left, right)] = {
                "from_system_id": left,
                "to_system_id": right,
                "from_system": next(display for system_id, display in names.values() if system_id == left),
                "to_system": next(display for system_id, display in names.values() if system_id == right),
                "online": status in {"online", "active"},
                "owner": owner,
                "route": route,
                "distance_ly": distance_ly,
                "friendly": friendly_text in {"yes", "true", "friendly"},
            }
    return [pairs[key] for key in sorted(pairs)]


def describe_tables(html: str, names: dict[str, tuple[int, str]]) -> str:
    """Return bounded table diagnostics without including request headers/cookies."""
    parser = _TableParser()
    parser.feed(html)
    if not parser.tables:
        return "HTML tables found: 0"
    lines = [f"HTML tables found: {len(parser.tables)}"]
    for number, table in enumerate(parser.tables, start=1):
        header = next((row for row in table if row and all(cell["kind"] == "th" for cell in row)), None)
        header_text = [cell["text"][:80] for cell in header] if header else []
        lines.append(f"Table {number}: rows={len(table)}, headers={header_text!r}")
        sample_rows = [row for row in table if row is not header][:4]
        for row in sample_rows:
            cells = []
            for cell in row:
                text = cell["text"]
                links = [value for value in cell.get("link_text", []) if value]
                matched = sorted({names[key][1] for key in [text.casefold(), *(value.casefold() for value in links)] if key in names})
                cells.append({"text": text[:80], "links": links[:3], "systems": matched})
            lines.append(f"  {cells!r}")
    return "\n".join(lines)


def fetch_page(url: str, *, timeout: int = 30) -> str:
    headers = {"User-Agent": "GTS-Bridge-Importer/1.0 (jump bridge map data import)"}
    cookie = os.environ.get("GTS_WIKI_COOKIE")
    if cookie:
        headers["Cookie"] = cookie
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            html = response.read().decode("utf-8", errors="replace")
    except URLError as error:
        raise RuntimeError(f"Could not fetch wiki page: {error}") from error
    if re.search(r"login required|please log in|you must be logged in", html, re.IGNORECASE):
        raise RuntimeError(
            "The wiki requires authentication. Set GTS_WIKI_COOKIE for this process, "
            "or provide an accessible page URL. The cookie is not stored by this tool."
        )
    return html


def write_bridge_file(path: Path, url: str, bridges: list[dict[str, Any]]) -> None:
    payload = {
        "format": "gts-jump-bridges-v1",
        "source_url": url,
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "bridges": bridges,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def load_bridge_file(path: Path) -> list[dict[str, Any]]:
    """Read normalized bridges produced by this importer."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("format") != "gts-jump-bridges-v1" or not isinstance(payload.get("bridges"), list):
        raise ValueError(f"Unsupported jump-bridge JSON format in {path}")
    return payload["bridges"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import jump bridges from a Goonswarm wiki table.")
    parser.add_argument("--url", default=DEFAULT_URL, help="Wiki page URL.")
    parser.add_argument(
        "--sde-dir", type=Path, default=_default_sde_dir(),
        help="SDE JSONL directory (defaults to the newest bundled JSONL dataset).",
    )
    parser.add_argument("--output", type=Path, default=Path("jump_bridges_wiki.json"), help="Output JSON path.")
    args = parser.parse_args(argv)
    try:
        names = _system_names(args.sde_dir)
        html = fetch_page(args.url)
        bridges = extract_bridges(html, names)
        if not bridges:
            details = describe_tables(html, names)
            raise RuntimeError(f"No bridge pairs were found. Wiki table diagnostics:\n{details}")
        write_bridge_file(args.output, args.url, bridges)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as error:
        print(f"bridge import failed: {error}", file=sys.stderr)
        return 1
    print(f"Saved {len(bridges)} bridge links to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
