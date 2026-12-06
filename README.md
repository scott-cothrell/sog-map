# SOG System Map

Standalone PySide6 prototype for viewing the full EVE system map. It opens around Jita; the initial jump radius only controls the startup framing.

## Setup

From this directory, activate the project-local virtual environment in PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

The environment includes a project-local Python runtime, so activation and execution do not require the original Python installation. If you need to run a command without activating it, use `.\.venv\Scripts\python.exe`.

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m gts.ui.map_demo
```

## Build the Windows application

The build produces a portable folder containing `SOG System Map.exe`, its runtime, and the bundled SDE data. It does not require Python on the target computer. From PowerShell, install the build dependency and run the build script:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\build_windows.ps1
```

The executable is written to `dist\SOG System Map\SOG System Map.exe`. Distribute the complete `dist\SOG System Map` folder; the executable relies on files alongside it.

The bundled CCP SDE subset is build **3772124** (release `20261202T110648Z`) and contains the system, gate, region, and NPC-station files used by the demo. Release details are in `gts/eve-online-static-data-3772124-jsonl/sde-release.json`. The previous dataset is retained under `gts/archive/`. Hover over a system to see its security, region, planet/gate/station counts, and other static details. Use **Universe** to fit all regions; pan and zoom to explore. Region watermarks strengthen as you zoom out.

The map fetches current sovereignty claims from CCP ESI when it opens. Hover over a system to see its alliance or faction holder, or whether it is unclaimed. **Refresh Sovereignty** fetches the claims again. If ESI is unavailable or a system is absent from the response, its sovereignty displays as **Unknown**.

## Jump bridges

This project includes `jump_bridges_wiki.json`, the last imported bridge snapshot. To display it:

```powershell
.\.venv\Scripts\python.exe -m gts.ui.map_demo --bridge-json .\jump_bridges_wiki.json
```

To refresh it from the Goonswarm wiki:

```powershell
.\.venv\Scripts\python.exe -m gts.persistence.bridge_wiki --output .\jump_bridges_wiki.json
```

If the wiki requires authentication, set `GTS_WIKI_COOKIE` in the current PowerShell process before importing. The importer omits the page's Password column and does not write the cookie to disk.

The map can instead use the SOG runtime bridge data with `--dynamic-pbuf PATH`, or hide bridges with `--no-bridges`.

## SDE Data Dictionary

The bundled SDE subset is read-only JSON Lines (JSONL): one JSON object per record. CCP's table-specific identifier fields are used as record keys. Names and descriptions may be localized objects keyed by language code; use `en` for English where available. Fields can be absent when they do not apply.

### `mapSolarSystems.jsonl` (8,490 records)

One record per solar system.

| Field | Meaning |
|---|---|
| `solarSystemID` | Solar system ID. |
| `name` | Localized system name. |
| `regionID`, `constellationID` | Parent region and constellation IDs. |
| `position` | Three-dimensional world position in meters (`x`, `y`, `z`). |
| `position2D` | Optional two-dimensional map-display position (`x`, `y`); not present for every system. |
| `securityStatus` | Numeric security value. |
| `securityClass` | SDE security-band classification. |
| `stargateIDs` | IDs of gates located in the system; use `mapStargates.jsonl` for destinations. |
| `planetIDs`, `starID` | IDs of planets and the system's star. |
| `radius` | System-space radius in meters. |
| `luminosity` | Star/system luminosity value. |
| `factionID` | Owning or associated faction ID, when defined. |
| `border`, `fringe`, `corridor`, `international`, `regional`, `hub` | Boolean map/topology classifications; fields are optional. |
| `wormholeClassID` | Wormhole-space class/category identifier when applicable. |
| `disallowedAnchorCategories`, `disallowedAnchorGroups` | Lists of category/group IDs that cannot be anchored in the system. |
| `visualEffect` | Optional visual-effect identifier. |

### `mapStargates.jsonl` (13,982 records)

One directed gate record per endpoint; normal connections are represented at both ends.

| Field | Meaning |
|---|---|
| `stargateID` | Stargate ID. |
| `name` | Localized gate name. |
| `solarSystemID` | System containing this gate. |
| `destination.solarSystemID` | Destination system ID. |
| `destination.stargateID` | ID of the matching destination gate. |
| `position` | Gate position in 3D world coordinates, in meters. |
| `typeID` | Static-data type ID for the gate object. |

### `mapRegions.jsonl` (114 records)

One record per region.

| Field | Meaning |
|---|---|
| `regionID` | Region ID. |
| `name`, `description` | Localized region name and description. |
| `constellationIDs` | IDs of member constellations. |
| `position` | Three-dimensional region/map position in meters. |
| `factionID` | Associated faction ID, when defined. |
| `nebulaID` | Background nebula identifier, when defined. |
| `wormholeClassID` | Wormhole-region class/category identifier when applicable. |

### `npcStations.jsonl` (5,211 records)

One record per NPC station.

| Field | Meaning |
|---|---|
| `stationID` | Station ID. |
| `name` | Localized name when present. Otherwise, the loader derives it from the orbit, owner corporation, and operation using CCP's celestial naming rules. |
| `solarSystemID` | System containing the station. |
| `position` | Station position in 3D world coordinates, in meters. |
| `typeID` | Static-data station type ID. |

### Station-name reference tables

The following bundled SDE tables provide the references needed to derive station names when CCP's `npcStations` record omits `name`. The planet and moon tables are filtered to station orbits and the parent planets those moon orbits require.

| File | Records | Fields used |
|---|---:|---|
| `mapPlanets.jsonl` | 3,652 | `planetID`, `celestialIndex`, `solarSystemID` |
| `mapMoons.jsonl` | 3,819 | `moonID`, `orbitID`, `orbitIndex`, `solarSystemID` |
| `npcCorporations.jsonl` | 283 | `corporationID`, localized `name` |
| `stationOperations.jsonl` | 70 | `operationID`, localized `operationName` |

Planet orbit names use the solar-system name and Roman-numeral celestial index. Moon orbit names append `- Moon <orbitIndex>` to their parent planet name. Station names then append the owner corporation and, when `useOperationName` is true, the operation name.
| `ownerID` | Owning corporation/entity ID. |
| `operationID` | Station operation ID. |
| `orbitID`, `orbitIndex` | Orbiting celestial ID and orbit index, when available. |
| `celestialIndex` | Station's celestial index. |
| `useOperationName` | Whether the operation name is used in station naming. |
| `reprocessingEfficiency` | Base reprocessing efficiency. |
| `reprocessingHangarFlag` | Hangar flag used for reprocessing. |
| `reprocessingStationsTake` | Station tax/take applied to reprocessing. |

### Relationships and interpretation

- System `regionID` and `constellationID` values reference IDs in region/constellation SDE data; this bundle does not include a separate constellation file.
- System `stargateIDs` reference `_key` values in `mapStargates.jsonl`; gate destinations are stored in each gate's `destination` object.
- Station `solarSystemID` references a system `_key`; system `starID` and `planetIDs` reference celestial IDs not expanded in this bundle.
- IDs such as faction, type, owner, nebula, category, and group IDs require their corresponding SDE lookup tables to resolve to names; those lookup tables are not part of this subset.
- `position` is 3D world-space data. A map projection such as X/Z is a display choice and must not overwrite source coordinates. `position2D` is precomputed display-oriented data where present.
- This bundle does not encode dynamic wormhole connections; J-space wormhole routes change over time and are separate from static stargates.
