# Test Suite Proposal

## Purpose and current state

This proposal describes an automated test suite for the SOG map application. The project currently has no automated test directory, test configuration, or declared test dependencies. `gts/ui/evescout_test.py` is a manually launched live API inspection window, not an automated test suite. The application has useful seams for testing: JSONL loading, graph construction, routing, persistence decoders, and UI methods are separable from network calls.

The suite should be deterministic, run without internet access or a user profile, and never read or write the user's real `APPDATA/GTS/dynamic_testing.pbuf`. Live ESI, EvE-Scout, and wiki checks should remain optional manual diagnostics, outside the default suite.

## Proposed layout and tooling

```text
tests/
  conftest.py
  fixtures/
    mini_sde/
      mapSolarSystems.jsonl
      mapStargates.jsonl
      mapRegions.jsonl
      npcStations.jsonl
    bridge_tables/
      headers_and_status.html
      headerless.html
  unit/
    test_sde_loader.py
    test_graph_layout.py
    test_route_planner.py
    test_jump_router.py
    test_pbuf.py
    test_bridge_wiki.py
    test_evescout.py
    test_sov.py
  ui/
    test_map_window.py
```

Use `pytest` as the runner. Add it as a development dependency or a `test` optional dependency in `pyproject.toml`; keep runtime dependencies unchanged. Use `pytest-qt` for Qt widgets and `pytest-cov` if coverage reporting is desired. Tests should use a Qt offscreen platform in CI. The existing `requirements.txt` is runtime-only and should stay that way.

## Private miniature SDE fixture

Create a small, checked-in test-only JSONL dataset under `tests/fixtures/mini_sde/`. It should be synthetic and contain only invented records and IDs, not copied player/runtime data. A miniature fixture is preferable to relying only on the 8,490-system production SDE bundle: it is fast, readable in review, stable across SDE updates, and lets tests deliberately encode edge cases.

The fixture should include:

- Two connected regions and constellations so loader relationships and edge classifications can be checked.
- A short branching graph with a unique shortest route and a longer alternate route.
- High-sec, low-sec, null-sec, and missing-security records.
- A route whose shortest path crosses a single low-sec articulation system, to test filtered-route diagnostics and blocker selection.
- A second route where a named avoid forces a detour, and one where all valid routes are blocked.
- A disconnected component and a J-space-style system without a stargate path into EVE Space.
- Reciprocal gate endpoint rows, plus a duplicate record case if the loader is expected to deduplicate.
- A station record and optional localized names to cover station counts and English-name extraction.

Tests must create any temporary files under pytest's `tmp_path`; fixture files themselves remain read-only. Add a fixture README describing that the records are synthetic and the expected graph.

## Coverage plan

| Area | What to verify | Method |
|---|---|---|
| Static SDE loader (`load_universe`) | English names, coordinates, security, region names, stations, gate adjacency, edge kind, connected distances, focus radius, missing optional fields, missing center system, malformed JSONL | Unit tests against `mini_sde`; use temporary malformed files for failure cases |
| Display graph and layout | EVE Space/J-Space partition, special Thera display node, deterministic J-space grouping, usable scene bounds, all expected systems assigned a position | Extract graph partition/layout into pure functions where practical; assert deterministic results and membership without pixel snapshots |
| Route Planner inputs | Start/destination lookup, comma-separated waypoint and avoid parsing, case-insensitive names, unknown system feedback, EVE/J-Space restrictions | Unit-test pure parsing/planning functions; widget tests for visible labels and field wiring |
| Gate path calculation | Shortest route, waypoints in order, named avoids, no route, same-system route, avoid endpoint conflict, duplicate waypoints, filtered endpoint behavior | Pure graph-routing tests over miniature graph; compare path IDs and hop count |
| Security filters and diagnostics | Each security checkbox excludes its class; missing security classification is handled consistently; all three checked short-circuits; impossible route reports first blocking system on the shortest unrestricted path | Table-driven graph tests; widget test that checks the three filter controls and summary text |
| Route overlay and summary | Overlay edges match the calculated path, old route is cleared/replaced, map switches to EVE Space, destination is centered, hop/system summary agrees with path, low/null security text coloring | Separate path-to-scene helper from window; Qt widget tests inspect scene items and QLabel rich text. Avoid brittle full-window image comparisons |
| Router selector / hybrid router | Router selection for routing options; gate, bridge, wormhole, station, beacon, and alternate edge costs; avoid systems and waypoints; no-route behavior | Unit tests with small in-memory `StaticStore` and `DynamicStore` graph objects |
| Jump-drive calculations/router | Range and fuel calculations, distance boundaries, fatigue/cooldown estimates, route reconstruction, avoid/security restrictions, no usable range, no path | Parameterized unit tests using small synthetic `SolarSystem` objects with explicit coordinates; assert boundary values and route IDs |
| PBUF decoder | Varint/fixed32/fixed64/length-delimited parsing, truncation and invalid wire types, recursion, signed values, defaults, nested dynamic entities and route parameters | Byte-level tests for decoder primitives plus synthetic encoded messages for domain mapping; never use a personal `.pbuf` |
| Bridge wiki import | Header aliases, positional columns, duplicate pairs, offline/friendly/status normalization, HTML entities and links, malformed or empty tables, fetch failures, output format | Fixture HTML plus mocked `fetch_page`/`urlopen`; write outputs only to `tmp_path` |
| EvE-Scout and sovereignty clients | Response shape normalization, filtering to expected hubs/claims, malformed payload, HTTP/network error handling | Mock the network boundary with representative JSON/text responses; no live calls in normal CI |
| UI startup and refresh threads | Window creates with fixture data, toolbar actions are wired, worker success/error updates status and items, controls are re-enabled on completion | `pytest-qt` with network functions monkeypatched; run with `QT_QPA_PLATFORM=offscreen` |
| CLI and packaging entry points | `--help`, invalid focus radius, missing SDE directory, expected exit/error handling | Subprocess tests using the project interpreter; do not start a long-lived GUI in these checks |

## Recommended testability improvements

1. **Extract route graph functions from `MapWindow`.** Put name resolution, ordered-waypoint BFS, avoid/security filtering, and shortest-unrestricted blocker selection into a pure routing module that accepts `systems`, `adjacency`, and options. Return a structured result (path or failure plus blocker/leg metadata); keep Qt responsible for translating that result into text and scene graphics.
2. **Extract layout and partition helpers.** The map constructor currently builds and paints both maps. Pure data helpers would allow layout and membership checks without constructing a large scene or needing a visible window.
3. **Inject network callables or fetch results.** `MapWindow` currently initiates network work during startup. Keep the production defaults, but let tests supply mocked fetchers or add a small service boundary so UI tests never contact external services.
4. **Isolate user paths.** Add an injectable config/data path where runtime dynamic data is introduced. Tests should point it at `tmp_path`; no test should silently follow `resolve_default_dynamic_store_path()` to a real profile.
5. **Keep route display as a projection.** Test a pure `RouteResult -> summary markup` formatter and `RouteResult -> overlay segments` mapper separately from Qt painting. This makes security colors and hop counts deterministic to assert.

## Suggested implementation order

1. Add pytest configuration, development dependencies, and the synthetic miniature SDE fixture.
2. Cover SDE loading and pure gate-route planning first, including waypoint order, avoids, the three security classes, the all-checked case, and blocker diagnostics.
3. Add PBUF and bridge-parser tests, which have strong input/output boundaries and do not need the UI.
4. Add jump-router tests using in-memory domain models.
5. Add offscreen Qt tests for planner controls, result rendering, route overlay replacement, and asynchronous refresh status.
6. Add a CI job that runs the deterministic suite without network access. Keep live service checks explicitly opt-in and clearly separate from CI.

## Acceptance criteria for the eventual suite

- A clean checkout can run the suite with one documented command and no credentials, personal data files, network, or interactive desktop.
- Route tests prove both the returned path and the explanatory blocker for constrained failures.
- UI tests do not depend on screen coordinates, display scaling, theme, or a screenshot matching pixel-for-pixel.
- Test fixtures are clearly synthetic, minimal, and independent of the bundled production SDE release.
- Failures identify the relevant module/case, and no test leaves persistent changes in the repository or user profile.
