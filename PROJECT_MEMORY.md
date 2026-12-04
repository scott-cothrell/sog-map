# SOG Map Demo: Resume Notes

## Project

- Standalone cross-platform Python/PySide6 map prototype.
- Project directory: `C:\Users\scott\PycharmProjects\garpa-map-demo`
- Main UI: `gts/ui/map_demo.py`
- Bundled enhanced SDE subset: `gts/eve-online-static-data-3421648-enhanced-jsonl`
- Launch: `\.venv\Scripts\python.exe -m gts.ui.map_demo`
- Python virtual environment uses Python 3.15 and PySide6. Do not run bytecode compilation commands that write into the project if avoidable; use `-B` / `PYTHONDONTWRITEBYTECODE=1` for checks.

## Current UI and data behavior

- Two map views selectable from the toolbar: **EVE Space** and **J-Space**.
- EVE Space includes only the stargate-connected component containing Jita; disconnected systems are excluded.
- J-Space contains the systems outside that component, grouped into regional rectangular grids for now. The grids use a regular layout with generous inter-system spacing; names are centered below their icons and shown at the normal overview zoom.
- The map selector uses a `QStackedWidget` so switching works in both directions.
- Toolbar has zoom +/- controls, preset dropdown, map selector, and system-name search. Search is activated with Enter, switches to the correct map, and centers the system.
- Zoom limits are 12% through 300%; mouse wheel and +/- honor the limits. Presets currently include 12%, 25%, 50%, 75%, 100%, 125%, 150%, 200%, 250%, and 300%. Manual zoom-entry was disabled because it behaved incorrectly.
- **Universe** fits the current EVE Space bounds.
- Gate and bridge pen widths scale with zoom (cosmetic-width visibility changes were reverted on user request).
- Jump bridge data loads only when passed with `--bridge-json` or a SOG pbuf argument; bundled snapshot is `jump_bridges_wiki.json`.

## Coordinates and layout decisions

- SDE system `position` is 3D world coordinate data (`x`, `y`, `z`), not a display layout.
- `position2D` is a separate 2D field where present; wormhole systems generally lack it.
- EVE Space uses the existing conventional 2D display projection (current UI derived from system x/y).
- J-Space was changed to X/Z projection, which the user confirmed is a major visual improvement.
- Current J-space grid layout deliberately prioritizes legible regional grouping over preserving intra-region exact geometry. SDE source coordinates remain untouched and must be used for calculations.
- Earlier pairwise repulsion implementation caused CPU churn and was removed. Do not reintroduce O(N^2) collision processing.

## SDE reference

- The bundle has four JSONL files: `mapSolarSystems.jsonl` (8,490), `mapStargates.jsonl` (13,978 directed endpoint records), `mapRegions.jsonl` (114), `npcStations.jsonl` (5,210).
- A field-by-field dictionary, relationships, coordinate explanation, and subset limitations are in `README.md` under “SDE Data Dictionary”.
- 2,597 J-numbered systems occur in 30 J-space regions in this bundle. Dynamic wormhole connections are not represented by static stargates.

## Recent work

- Added the SDE dictionary to `README.md`.
- Added this durable project handoff.
- Recent zoom search and map changes were checked with:
  `\.venv\Scripts\python.exe -B -m gts.ui.map_demo --help`
  This validates imports/argument setup, but does not fully exercise the GUI. When feasible, run the actual GUI and verify map switching, search, zoom limits, labels, and full bounds.

## Resume checklist

1. Read this file and `README.md`.
2. Inspect `gts/ui/map_demo.py` and `git status` before making edits; preserve any user changes.
3. Ask for filesystem access if needed because the project is outside the default workspace root.
4. Treat the existing J-space regular-grid display as the accepted baseline unless the user asks to revisit it.
5. Keep replies concise, terse, and professional.
