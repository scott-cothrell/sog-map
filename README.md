# SOG System Map

SOG System Map displays the EVE Online universe map, initially centered on Jita.

## Run

From the project folder in PowerShell, create and activate a virtual environment, install the requirements, and launch the map:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python .\gts\ui\map_demo.py
```

The application requires Python 3.11 or newer. The static universe data needed to display the map is included with the project; no separate SDE download is required.

## Use the map

- Pan and zoom to explore. Select **Universe** to fit all regions.
- Hover over a system to see its security, region, planet, gate, station, and sovereignty information.
- Sovereignty claims and holder-name lookups use separate local caches and expiry timers. The cache data must be downloaded from CCP's ESI and EvE-Scout's web API. Each cache refreshes independently when its own effective expiry arrives; data in the other cache is reused while it remains valid. The About page shows both effective expiry times.
- After a successful ESI response, its cache expires 30 minutes after retrieval if the response has no `Expires` value. If it has an `Expires` value, the cache expires at a randomly selected time 3 to 5 minutes after that value.
- If a request fails, the application keeps showing the last successfully retrieved data for that cache and retries once per minute for up to 10 minutes. After 10 minutes, retries for that cache stop until the application restarts. The other cache continues on its own timer.
- Use **Configuration** to toggle known jump bridges, Thera wormholes, and Turnur wormholes independently.

If sovereignty data cannot be retrieved, or a system is missing from the response, its sovereignty is shown as **Unknown**.

## Optional launch arguments

```powershell
python .\gts\ui\map_demo.py --help
```

- `--no-bridges` starts with jump bridges and wormhole connections unchecked.
- `--bridge-json <path>` loads bridge connections from a JSON file instead of the default data. For example: `--bridge-json .\jump_bridges_wiki.json`.
- `--sde-dir <path>` uses universe data from another directory.
- `--dynamic-pbuf <path>` uses a different dynamic data file.

## Acknowledgments

SOG-Map is an independent, third-party utility for EVE Online players. It is not affiliated with, endorsed by, or sponsored by CCP hf. or Fenris Creations.

EVE Online and related materials are used under the applicable EVE Developer License Agreement.

© 2014 CCP hf. All rights reserved. “EVE”, “EVE Online”, “CCP”, and all related logos and images are trademarks or registered trademarks of CCP hf.
