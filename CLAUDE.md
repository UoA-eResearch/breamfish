# Working on breamfish

A public repo. A fishing-conditions site for Bream Bay and Urquharts Bay with a seabed map, shaded relief and a snapper habitat index, growing in stages. Read [docs/roadmap.md](docs/roadmap.md) for the stages and [docs/data-sources.md](docs/data-sources.md) for which sources are verified.

## Commands

```bash
uv sync                                   # Python env (3.13+; the server runs 3.14)
uv run breamfish refresh                  # live run, writes ./data/published/
uv run ruff check . && uv run ruff format --check . && uv run pytest -q
cd web && npm ci && npm run dev           # app at :5173, serves ../data/published at /data/
cd web && npm run build                   # type-check + production build
python3 scripts/fetch_static_layers.py    # refresh reserves + ramps GeoJSON (committed)
scripts/make_basemap.sh                   # rebuild the self-hosted basemap (committed)
uv run python scripts/build_seabed.py     # rebuild the seabed grids (committed; needs LINZ_API_KEY once)
uv run python scripts/build_relief.py     # rebuild the relief tiles and rough ground (committed; after build_seabed.py; no key)
uv run python scripts/build_habitat.py    # rebuild the habitat index and the hourly index's inputs (committed; run after build_seabed.py, build_currents.py or a species file change)
python3 scripts/fetch_habitat_points.py   # refresh the snapper records the index is tested against (committed)
uv run python scripts/build_currents.py CONSTANTS.npz ABOUT.json  # rebuild the tidal currents after a tide run (committed; docs/currents.md)
uv run python scripts/build_boats.py URL  # rebuild the boats layer from the cluster's boats/site.json (committed)
uv run python scripts/build_imagery.py data/planet/raw/ORDER/PSScene  # build a satellite picture's tiles from a fetched order (retired from the map 6 Dec 2026; no key; docs/imagery.md)
uv run python scripts/build_aerial.py     # build the aerial photo's tiles from LINZ's survey (NOT committed: 135 MB; `--sheets` for a trial; no key; docs/imagery.md)
BREAMFISH_AERIAL_URL=ADDRESS uv run breamfish aerial  # what the server runs daily: fetch the aerial archive by version, check size and hash, keep the last good one
uv run --env-file .env python scripts/planet_search.py  # what Planet holds of the bay and what the key may download; search only, needs PL_API_KEY in .env
uv run --env-file .env python scripts/planet_order.py days  # usable PlanetScope days; `order --day D` shows an order, `--place` places it (uses quota), `fetch ID` downloads to data/planet/raw/
uv run --env-file .env python scripts/planet_monthly.py --root data/planet/monthly --dry-run  # what the monthly job would order: search only, orders nothing; `--count` counts what is held and asks Planet nothing; `--order` is for the cluster's scheduled job alone (docs/boats.md, "The monthly job")
uv run python scripts/planet_boats.py scan ORDER_DIR OUT_DIR --land LAND.tif  # trial boat count on one day's PlanetScope pictures; `land LAND.tif ORDER_DIR...` makes the land file from several days; `--other-days OUT_DIR...` drops rocks that other days' counts show; all under data/planet/ (docs/boats.md)
```

## Layout

- `src/breamfish/`: pipeline. `config.py` holds zones and every threshold; `publish.py` defines the JSON the frontend reads.
- `web/src/data.ts`: the TypeScript mirror of that JSON. Change both sides together.
- `wind_fine.json` (`publish.build_fine_wind`, `sources/cluster_wind.py`): our own 1 km wind forecast, run on a cluster and fetched from the address in `BREAMFISH_FINE_WIND_URL`. Optional and on trial: with no address the source does not exist. The site draws it for the hours it has, labelled as on trial; `?fine=0` hides it. The same `VectorField` shape, so `flow.ts` draws either.
- `wind.json` (`publish.build_wind`, `VectorField` in `data.ts`): the forecast wind at a lattice of model cells, set out in `config.WIND_LATTICE`. `web/src/flow.ts` draws it moving over the map and can draw any field published in that shape.
- `web/public/`: committed static assets (tiles, fonts, sprites, layers, the seabed grids).
- `scripts/seabed/` and `scripts/build_seabed.py`: the hand-run seabed build, described in [docs/seabed.md](docs/seabed.md). `web/src/seabed.ts` reads what `scripts/seabed/publish.py` writes; change both sides together.
- `scripts/build_relief.py`, with `scripts/seabed/relief.py` (shading, rough ground) and `tiles.py` (map tiles in PMTiles archives): the second hand-run build. It writes `web/public/tiles/relief_*.pmtiles` and `web/public/seabed/fine_roughness.bin.gz`, and owns two entries of the seabed manifest (`relief`, `layers.fine_roughness`) and the last section of `docs/seabed-report.md`. `build_seabed.py` carries those over when it rewrites the rest. `web/src/map.ts` adds the archives as raster sources through the `pmtiles` protocol.
- `src/breamfish/habitat.py` and `src/breamfish/species/snapper.toml`: the habitat index and everything it is built from, described in [docs/habitat.md](docs/habitat.md). `scripts/build_habitat.py` writes `web/public/habitat/`; `web/src/habitat.ts` and `web/src/methods.ts` read it. `grids.py` and `nztm.py` read grids and project points without numpy.
- `src/breamfish/habitat_hours.py`: the catch forecast, the season's habitat index with the hour's tide and the day's water temperature laid over it, made on the server for each hour of the forecast and published as `habitat_hours.json` and a file a day (docs/habitat.md, "By the hour"). Its factors are the ones marked `hourly = true` in the species file. It reads `src/breamfish/species/snapper_hourly.json` and `.bin.gz`, which `scripts/build_habitat.py` writes from the tide model's constants and which are tied to their version. `HabitatHours` and `HabitatDay` in `web/src/data.ts` mirror what it publishes; change both sides together. On trial. When any of it is missing the map shows the season's index.
- `scripts/build_boats.py` and `web/public/boats/`: boats seen in Sentinel-2 pictures, counted on the cluster and committed as 1 km squares, described in [docs/boats.md](docs/boats.md). `BoatsManifest` in `web/src/data.ts` mirrors its manifest; change both sides together. On trial, and never called fishing spots: it shows where boats were, not where fish are.
- `scripts/planet_monthly.py`: the monthly job that counts boats in PlanetScope pictures, run on the cluster, described in [docs/boats.md](docs/boats.md) ("The monthly job"). Its limits are in one place at the top, each with whose decision it was. `src/breamfish/sources/cluster_boats.py` reads what it publishes (the address in `BREAMFISH_PLANET_BOATS_URL`; with none the source does not exist), `publish.build_planet_boats` writes `boats_planet.json`, `PlanetBoats` in `web/src/data.ts` mirrors it and `web/src/planetboats.ts` draws it; change both sides together. On trial, credited to Planet, and never called fishing spots. It holds no boat's position.
- `scripts/build_imagery.py` and `scripts/imagery/`: a satellite picture of one day, made by hand from PlanetScope pictures as map tiles, described in [docs/imagery.md](docs/imagery.md). Retired from the map on 6 December 2026 in favour of the aerial photo, which shows the same things more sharply: its tiles and manifest are no longer committed and the map no longer reads them. The build is kept, and the aerial build shares its `tiles.py` and `tone.py`; docs/imagery.md says how to bring the picture back.
- `scripts/build_aerial.py` with `scripts/imagery/aerial.py`, and `src/breamfish/aerial.py`: LINZ's aerial photo of the shore, the map's *Aerial photo* switch under "Also show", described in [docs/imagery.md](docs/imagery.md). The archive is too large to commit: it is built by hand, published from the cluster, fetched by the server with `breamfish aerial` (standard library only) into `<data dir>/aerial/`, and served from `/aerial/`. `aerial.json` is its manifest three times over: `manifest()` in the build writes it, `parse()` in `src/breamfish/aerial.py` checks and republishes it, `AerialManifest` in `web/src/data.ts` reads it; change all three together. With no address or no archive the map offers no photo. Always shown with LINZ's credit.
- `src/breamfish/harmonic.py`, `currents.py` and `tide_currents.*`: tidal currents, predicted on the server from committed constants, published as `currents.json` and a file a day, described in [docs/currents.md](docs/currents.md). `CurrentsIndex` in `web/src/data.ts` mirrors it; `web/src/currents.ts` reads it. `tiderun.py` gives the run of the tide at the places named in `tide_currents.json`, as `tide.places` in `conditions.json` (`TidePlace` in `data.ts`); `config.TIDE_RUN` holds its limits, and `conditions.best_window` chooses the best hours of a day, which the browser only words. `scripts/currents/` makes the tide model's inputs and reads its output; the model runs on the cluster. On trial, and never said to be for navigation.
- `web/src/paint.ts`: paints any grid onto the map a tile at a time. `web/methods.html` is the second page of the site.
- `.github/workflows/ci.yml`: tests, builds, and publishes the `release` branch that the server runs.

## Rules that are easy to break

- **No secrets here, ever.** Keys live in eyaml in the private Puppet control repo and arrive as environment variables (`/etc/breamfish/env`). Read them with `os.environ.get`, and make the code work without them.
- **The browser calls nobody but this site.** All sources are fetched server-side and republished. No CDN scripts, fonts or tiles. The nginx Content-Security-Policy enforces this, so a third-party URL will simply break.
- **No runtime dependence on an LLM or any paid API.** Anything of that kind is an optional batch step that is skipped cleanly when no key is present.
- **The formula lives in Python only.** The frontend displays what the pipeline computed; it never recomputes a rating or score.
- **The site never depends on the cluster.** What the cluster publishes is read as something that may be late, missing or wrong: checked value by value, dropped when old, and always with the public forecast to fall back on. An optional source is marked `optional` in `status.json` and does not count towards `ok`.
- **Publish atomically and never replace good data with nothing.** Keep `status.json` honest about stale or failed sources.
- **Call it what it is.** Ratings are "comfort" for conditions. The season's fish layer is a "habitat index". The hourly one is a "catch forecast": the owner's decision of 5 December 2026, that the fish layer is worded as a catch forecast or catch probability and is not to be only a comfort estimate. Say beside it what it is built from, and that it is on trial until it has been tested against catches. It is shown as five classes: a figure for the chance of a catch needs catch records to fit it to, and there are none yet. No solunar tables, moon phase or barometric pressure as inputs.
- **Every number in a species file says where it comes from.** A curve has a `basis` (what is published) and a `judgement` (what was decided here); evidence cites a reference that says how much of it was read. Do not add a figure from memory: read the source, or mark it as judgement.
- **Rebuild what depends on what you changed.** The habitat grids are built from the seabed grids and the species file; `tests/test_habitat_build.py` fails until `scripts/build_habitat.py` has been run and its output committed. The hourly index's inputs are built from the tide model's constants as well: currents constants first (`build_currents.py`), then habitat (`build_habitat.py`). The relief and rough ground are built from the seabed grids too: after `build_seabed.py`, run `build_relief.py`.
- **Shade only what was measured.** The relief comes from the LiDAR and the multibeam, each on its own grid. Never shade the charted surface or the drawing grid: between soundings the shape is a guess.
- **Planet's original files are never committed.** The plan (education and research, non-commercial) allows things made from the pictures, such as map tiles and boat counts, to be published; it forbids handing on the files as ordered. Downloads stay under `data/planet/` (ignored). What is published is made from them and credited to Planet. Placing an order uses a monthly quota: say what it will cost first. The one standing yes is the owner's of 3 December 2026 for the cluster's scheduled job, under 2,400 km² a month; `planet_monthly.py --order` refuses to run anywhere else.
- **Rough ground feeds nothing.** `fine_roughness` is published and shown. It is not an input to bottom type, distance to reef or the habitat index until that has been tested ([docs/roadmap.md](docs/roadmap.md)).
- **The relief archives are 16 MB of committed binary.** Rebuilding them adds that to the history each time the bytes change. Tell the user before committing a build that takes them past 20 MB.
- **The 20 m drawing grid is for drawing.** Slope, roughness, distances and the habitat index come from the 100 m grid only.
- **Times:** UTC in data, `Pacific/Auckland` for display. LINZ tide tables are in local time.
- Keep the Python small and plain (stdlib, httpx, astral). No framework. New dependencies need wheels for Python 3.14, because the server installs with `pip --require-hashes` and has no compilers.
- **Geospatial libraries stay in the `dev` group.** numpy, rasterio, scipy and contourpy are for `scripts/` and the tests only. Nothing under `src/breamfish/` may import them: the server installs the runtime dependencies alone.
- **Depths are metres below chart datum at Marsden Point.** A source on another datum is converted in `scripts/seabed/depth.py`, with the figure's origin beside it.

## Deploying

Merging to `main` is the deploy: CI publishes `release`, and the server's Puppet agent picks it up within 30 minutes. Server configuration (nginx, certificate, systemd units, the checkout itself) is in the Puppet control repo under `site::profile::breamfish` and `site::profile::breamfish_web`; change it there, not on the server. See [docs/runbook.md](docs/runbook.md).
