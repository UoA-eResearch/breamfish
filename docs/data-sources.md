# Data sources

What the site uses now, and what was checked for later stages. Every entry says how it was verified: **probed** means a live request for the Bream Bay box succeeded on 26 November 2026; **read** means it was read on a web page and not tested; **failed** means the request did not work.

Study box: latitude -36.12 to -35.78, longitude 174.38 to 174.80. This includes the Hen and Chickens.

## In use (stage 0)

| Source | Used for | Access | Licence and attribution |
|---|---|---|---|
| [Open-Meteo forecast](https://open-meteo.com/en/docs) | Wind, gusts, direction, rain, cloud, air temperature | `api.open-meteo.com/v1/forecast`, no key, several points per request | Data CC BY 4.0. Free tier is **non-commercial**, under 10,000 calls a day. The pipeline makes two requests an hour for the zones (three points each) and one for the wind lattice (48 points): about 1,300 calls a day as Open-Meteo counts them. |
| [Open-Meteo marine](https://open-meteo.com/en/docs/marine-weather-api) | Wave and swell height, period, direction; sea temperature | `marine-api.open-meteo.com/v1/marine`, no key | Same terms |
| [LINZ tide predictions](https://www.linz.govt.nz/products-services/tides-and-tidal-streams/tide-predictions) | High and low water at Marsden Point (standard port 079) | One CSV per year, 2023 to 2028: `static.charts.linz.govt.nz/tide-tables/maj-ports/csv/Marsden%20Point%20YYYY.csv` | CC BY 4.0, Toitū Te Whenua Land Information New Zealand |
| DOC marine reserves | No-take reserve polygons | ArcGIS feature service, fetched by `scripts/fetch_static_layers.py` and committed | CC BY 4.0, Department of Conservation. Indicative; the Order in Council is the legal boundary. |
| OpenStreetMap | Basemap and boat ramps | Protomaps daily build, extracted by `scripts/make_basemap.sh`; ramps from Overpass | ODbL, © OpenStreetMap contributors |

Things to know about these:

- **Forecast resolution.** The weather model grid is about 9 km and the wave model about 8 km. Requested points snap to the nearest grid cell, and wave cells sit several kilometres offshore. Nothing here resolves the harbour entrance or the shelter of Urquharts Bay.
- **The wind drawn on the map is the same forecast at 48 points** (probed 27 November 2026). A request for a lattice of 8 rows by 6 columns from 35.70° S, 174.30° E, with `cell_selection=nearest`, came back as 48 different model cells: rows 0.0703° of latitude apart (7.8 km), cells about 0.116° of longitude apart (10.5 km), each row starting a little further west than the one above. With `cell_selection=sea` several points collapse onto one cell, so the lattice uses `nearest` and includes the model's land cells. The response header `X-RateLimit-Cost` was 48: one call per point. `wind.json` publishes each row's own longitudes, and the pipeline refuses the answer if the points stop landing on rows of different cells, which would mean the model behind the API has changed. Since 5 December 2026 the catch forecast reads the same field for wind against tide: each point of the tide model takes the nearest cell, which comes to 12 of the 48, land cells among them ([habitat.md](habitat.md#wind-against-tide)).
- **The sea temperature is a forecast model's figure for the surface of the open bay**, and since 5 December 2026 the catch forecast reads it ([habitat.md](habitat.md#what-the-temperature-is)). The three zones' points snap to three model cells (35.875° S 174.625° E, 35.958° S 174.625° E, 35.958° S 174.708° E), all in open water 7 km or more east of Marsden Point. None is the shallows, the harbour or the bottom. Asked for by hand for 1 December 2025 to 4 December 2026, the three cells' monthly means were within 1 °C of each other, and within half a degree in most months: from 15.2 to 15.3 °C in August to 21.6 to 22.0 °C in February. Hourly values ran from 14.6 to 22.7 °C, with a swing of 0.3 to 0.9 °C within a day. One year only. What would do better is under "Ocean", below.
- **Tide times are local.** The LINZ CSV header says "Local Std or Daylight Time". The pipeline converts to UTC; a slip here is a one-hour error for half the year.
- **The tide curve is interpolated** between predicted highs and lows with a cosine. Good to a few centimetres mid-tide, not a harmonic prediction.

## On trial: our own 1 km wind forecast

Shown on the map, labelled as on trial. See "Where a cluster helps" in [roadmap.md](roadmap.md), and how it compares with measured wind in [wind-check.md](wind-check.md).

| Source | Used for | Access | Licence and attribution |
|---|---|---|---|
| [NOAA GFS](https://www.nco.ncep.noaa.gov/pmb/products/gfs/), 0.25° global forecast | What the regional model starts from and is steered by at its edges | NOAA's filter service, `nomads.ncep.noaa.gov/cgi-bin/filter_gfs_0p25.pl`, no key: a box around New Zealand, every three hours to 72 hours, about 7 MB a file | Public domain (US Government work); NOAA asks to be credited |
| [WRF](https://github.com/wrf-model/WRF) 4.8.1, run on the vhpc cluster | The 10 m wind at 1 km around the bay, hourly to 72 hours | Published by the cluster to a public object-store address; the server is told the address in `BREAMFISH_FINE_WIND_URL` | The model is public domain (UCAR). The forecast is ours. |
| WRF's static geographic data | The model's terrain and land use | Fetched once to the cluster | Various public sources, listed by UCAR. Terrain is GMTED2010 at 30 arc-seconds, about 900 m. |

Things to know about these:

- **Probed 28 November 2026.** Twenty-five GFS files for one forecast (171 MB) came down in 86 seconds, eight at a time. From the cluster a single connection overseas runs at about 0.1 MB/s, but connections do not slow each other.
- **The terrain is coarser than the model.** At 1 km the model's own terrain puts Bream Head at 116 m; it is about 470 m. Finer terrain data would help a little, but a ridge that narrow needs a model finer than 1 km.
- **The lattice the site draws is 0.02°** (about 2.2 by 1.8 km), read off the 1 km model by interpolation. A model shows nothing finer than several of its own cells.
- **How it is judged.** Northport's public weather page (`northport.co.nz/weatherfeed`, read 28 November 2026) gives measured wind at Berth 2, Marsden Pt Lead, One Tree Point, Portland and two other spots in the port, updated about every ten minutes, and wave height, period and direction from two wave-rider buoys. The cluster records it every ten minutes and compares both forecasts with it at the same hours and lead times. It is not shown on the site: Northport publishes it for navigation, with a disclaimer and no licence. Northport does not say where its sensors are; the positions used are the places they are named after (OpenStreetMap), probably within about 1 km. All are in the harbour, not over the open bay, so they test the forecast at its edge. The wave buoys could later check the wave forecast the same way.
- **Nothing here is a second opinion yet.** WRF is steered by GFS; the wind the site draws for everyone is a different forecast. Where they agree is not independent evidence that either is right.

## On trial: tidal currents

Predicted by our own tide model; see [currents.md](currents.md).

| Source | Used for | Access | Licence and attribution |
|---|---|---|---|
| [EOT20](https://doi.org/10.17882/79489) global ocean tide model | The tide along the model's open edge | SEANOE, no registration; one 2.3 GB archive, of which the ocean half (1.2 GB) was fetched once and only the corner round the bay kept | CC BY 4.0 (a badge on its page; the files' own licence field says "None"). Hart-Davis and others 2021 |
| [SCHISM](https://github.com/schism-dev/schism) 5.13 | The model | Built on the cluster, without ParMETIS (its licence is restrictive) | Apache 2.0 |
| Marsden Point sea level, hourly, [1984](https://doi.org/10.1594/PANGAEA.439371) and [1985](https://doi.org/10.1594/PANGAEA.439372) | Checking the model's levels | PANGAEA, two text files | CC BY 3.0, University of Hawaii Sea Level Center |
| A current meter on MacDonald Bank, 28 hours of 1 and 2 June 2016: the supporting file of [Parsons and others 2018](https://doi.org/10.1371/journal.pone.0186889) | Checking the model's current at one place | [One text file](https://doi.org/10.1371/journal.pone.0186889.s001) from the journal; kept under `data/currents/`, not committed | CC BY 4.0. Parsons, MacDonald, Buckthought and Middleton (2018), PLoS ONE 13(1): e0186889 |

Read 29 November 2026:

- **No table of Marsden Point's tidal constituents is published** by LINZ, NIWA or the regional council that could be found. They were fitted to the 1984 to 1985 record above and, to check it, to LINZ's predictions for 2026. The two agree (M2 0.89 m and 221°, against 0.93 m and 217°). The record's times are UTC: the fit would be hours out otherwise.
- **Currents, as other people's models and measurements give them.** Northport's consent application (LU2200107, "Existing environment", on wdc.govt.nz): 1.1 to 1.3 m/s depth-averaged at springs at Marsden Point and up to 1.5 m/s off Home Point. MetOcean Solutions (February 2021) gives neaps at about half of springs near the port, and an ebb stronger than the flood. The 1.1 to 1.3 is repeated from one study of the 1980s. Vessel-mounted current measurements exist (MetOcean 2017, Crude Shipping Project) but not as public data.
- **Not used:** FES2022 and TPXO, which need registration; the council's gauge, with no open licence found.

Read 5 December 2026:

- **One measured current is published as data, and it is not at the entrance.** Parsons and others (2018), a study of young snapper sheltering in artificial seagrass, kept a current meter on MacDonald Bank, inside the harbour, 3 km north-north-west of Marsden Point. The paper was read in full. Its supporting file opens with the meter's depth, speed and direction every ten minutes for 28 hours. The file does not say how its "year days" are counted, at what height the speed was taken, or whether its bearings are true or by compass; [currents.md](currents.md) says how each was dealt with. The same file has speeds from March 2016 beside the fish counts, without times, which were not used.
- **LINZ's tide table for Marsden Point, 2026**, already fetched for the forecast, is also a check on the model: its high and low waters are set against the model's in [currents.md](currents.md). The file says its constituents have a reference date of 1 January 2016. Which years of record they were fitted to is not said there, and LINZ's page on the standard ports refused the fetch (403).

## On trial: boats seen from space

Shown on the map as its own layer, labelled as on trial. How it is made and checked: [boats.md](boats.md).

| Source | Used for | Access | Licence and attribution |
|---|---|---|---|
| [Sentinel-2 L2A](https://registry.opendata.aws/sentinel-2-l2a-cogs/), tile 60HTF, 408 pictures with less than 60% cloud, July 2017 to November 2026 | Finding boats on clear water at about 11:25 New Zealand time | Read once on the vhpc cluster from the public archive on AWS through the [Earth Search](https://earth-search.aws.element84.com/v1) catalogue, no key. The site serves only the 1 km counts made from them | Copernicus data terms: free and open. Credit shown with the layer: "Contains modified Copernicus Sentinel data 2017–2026" |
| [Qwen3-VL-8B-Instruct-FP8](https://huggingface.co/Qwen/Qwen3-VL-8B-Instruct-FP8), run on the cluster's L4 with vLLM 0.34 | Saying whether each candidate is a boat, cloud, a wave or something else | Weights fetched once to the cluster (9.9 GB) | Apache 2.0 |

Things to know about these:

- **The site depends on neither.** The counts are committed files; the cluster and the model are needed only to make them again.
- **Pixels are 10 m.** A boat is seen mostly by its wake. Planet's daily 3 m pictures would be much better; a key arrived on 3 December 2026 and one day has been ordered. The plan allows PlanetScope only, 3,000 km² of downloads a month, each picture about 30 days after it is taken ([boats.md](boats.md); `scripts/planet_search.py` asks what is there, `scripts/planet_order.py` orders and fetches). The owner read the plan's terms on 3 December 2026: things made from the pictures (map tiles, counts) may be published in an application like this one, the files as ordered may not be handed on unaltered, and nothing may be used commercially. So the ordered files are never committed; what is made from them may be. The University of Auckland's GeoData Hub (`geodatahub.library.auckland.ac.nz`) lists Northland Regional Council aerial imagery and a Sentinel mosaic, behind University logins; its terms for a public site are unchecked.

## On trial: boats in 3 m pictures

Shown on the map as its own layer, "Boats in 3 m pictures (on trial)", only while the server is given the address of a count. How it is made, its limits and what has been checked: [boats.md](boats.md), "The monthly job".

| Source | Used for | Access | Licence and attribution |
|---|---|---|---|
| [PlanetScope](https://www.planet.com) surface reflectance, 3 m, eight bands: a few clear passes a month over 174.42° to 174.64° east, 36.00° to 35.80° south | Counting boats at rest and under way, by 1 km square and stage of the tide | Ordered, fetched and counted on the vhpc cluster by `scripts/planet_monthly.py` (needs `PL_API_KEY` there). The pictures stay in the cluster's private storage. The cluster publishes the count, and the server fetches it from the address in `BREAMFISH_PLANET_BOATS_URL` a few times a day | Planet Education and Research Program, non-commercial. Credit on the map while the layer is on: "Boat counts made from imagery © 2025–2026 Planet Labs", with the years of the pictures. Cited in the sources on the How it works page (`methods.html#sources`): "Planet Team (20xx). Planet Application Program Interface: In Space for Life on Earth. San Francisco, CA. https://api.planet.com." |
| [LINZ tide predictions](https://www.linz.govt.nz/products-services/tides-and-tidal-streams/tide-predictions) for Marsden Point | The stage of the tide at each pass | The same yearly files the forecast uses, fetched by the job | CC BY 4.0, Land Information New Zealand |

Things to know about it:

- **Optional, and the site never depends on it.** With no address the source does not exist. With one, it is listed in `status.json` as `"optional": true`; when the count is missing or wrong the last good one stays, and when the job has plainly stopped the layer goes.
- **No picture and no boat's position leaves the cluster.** The count holds passes and the Sentinel-2 layer's 1 km squares. The job refuses to write anything else, and the server keeps only what it checks.
- **Orders use the owner's quota.** The job may place them by itself only on the cluster's schedule and under 2,400 km² a month (the owner's decision, 3 December 2026). Anywhere else an order needs asking first, with its cost.
- **It is where boats were, not where fish are**, and it is never called fishing spots.

## Retired: the satellite picture

Shown on the map from 3 to 6 December 2026, then retired in favour of the aerial photo, which shows the same things more sharply. Nothing of it is published now. How it was made, and how to bring it back: [imagery.md](imagery.md).

| Source | Used for | Access | Licence and attribution |
|---|---|---|---|
| [PlanetScope](https://www.planet.com) surface reflectance, 3 m, eight bands: the three pictures of the pass of 10 January 2026 at 22:52 UTC (11 January, 11:52 New Zealand time), clipped to 174.42° to 174.64° east, 36.00° to 35.80° south | A natural-colour picture of the harbour entrance and the northern bay, as map tiles | Ordered and fetched once with `scripts/planet_order.py` (needs `PL_API_KEY`), into `data/planet/raw/`, never committed. `scripts/build_imagery.py` makes the tiles from them and needs no key | Planet Education and Research Program, non-commercial. Credit on the map while the layer is on: "Imagery © 2026 Planet Labs". Cited in About: "Planet Team (2026). Planet Application Program Interface: In Space for Life on Earth. San Francisco, CA. https://api.planet.com." |

Things to know about it:

- **Only what is made from the pictures was published.** `web/public/tiles/imagery.pmtiles` (6.6 MB) and its manifest were committed until the picture was retired; Planet's files never were, and must not be.
- **The credit's wording and what may be published are the owner's reading of the plan's own terms** (3 December 2026), which are behind a login: publication here is of the kind they allow, and section 5 gives the two lines above. [imagery.md](imagery.md) has it in full.
- **The site does not depend on Planet.** The tiles are static files on this site. The browser never calls Planet.
- **Nothing is worked out from the picture.** It is shown, and that is all.

## On trial: the aerial photo

The map's *Aerial photo* switch, under "Also show", offered only when the server has its archive. How it is made, how it reaches the map and what it cannot tell you: [imagery.md](imagery.md#the-aerial-photo).

| Source | Used for | Access | Licence and attribution |
|---|---|---|---|
| [Northland 0.3m Rural Aerial Photos (2023-2025)](https://nz-imagery.s3-ap-southeast-2.amazonaws.com/northland/northland_2023-2024_0.3m/rgb/2193/collection.json), in [LINZ's public imagery catalogue](https://registry.opendata.aws/nz-imagery/): the 109 sheets of 1,904 that touch the site's frame, flown between November 2023 and March 2025 | A photograph of the shore, the harbour and the islands, as map tiles at about 1 m to a pixel | Read once by `scripts/build_aerial.py` from the public files on AWS, no key. The archive of tiles (134.9 MB) is not committed: it is published from the cluster and fetched by the server with `breamfish aerial` | CC BY 4.0, as the catalogue says (read 4 December 2026). Hosted and processed by LINZ, made by Landpro, licensed by the National Institute of Water and Atmospheric Research. Credit on the map while the layer is on, in LINZ's [own wording](https://www.linz.govt.nz/products-services/data/licensing-and-using-data/attributing-elevation-or-aerial-imagery-data) for a web application and linked to that page: "Sourced from LINZ. CC BY 4.0". The long form, with the licensor, is in the sources on the How it works page |

Things to know about it:

- **The licence and the credit were read from the source**, not remembered: the licence and the licensor from the survey's own catalogue entry, the wording from LINZ's attribution page, which names the same licensor for this survey. The build stops if the catalogue ever says otherwise.
- **The site does not depend on LINZ, AWS or the cluster for it.** The tiles are one file on this site's own server. If it is not there, the map offers no photo.
- **It is the only layer that is not in the repository.** Everything else the map draws is committed or published hourly. This one is fetched by the server once a day from an address in `BREAMFISH_AERIAL_URL`, checked against its size and SHA-256, and listed in `status.json` as `cluster_aerial`, optional.
- **Nothing is worked out from the photo.** It is shown, and that is all.

## In use (stage 1, the seabed layers)

These are fetched once by `scripts/build_seabed.py` on a development machine, not by the server. The grids built from them are committed under `web/public/seabed/`. Method and datum handling are in [seabed.md](seabed.md); the numbers for the committed build are in [seabed-report.md](seabed-report.md). All were fetched on 26 November 2026.

| Source | Used for | Access | Licence and attribution |
|---|---|---|---|
| [LINZ coastal LiDAR](https://registry.opendata.aws/nz-coastal/), "Whangārei to Bream Bay" and "Mangawhai to Snells", flown March 2025 | Depth, slope and roughness near the coast: 27% of the sea in the box | Public bucket, no key: `nz-coastal.s3.ap-southeast-2.amazonaws.com/<region>/<survey>/dem_10m/2193/<tile>.tiff`. Tiles AX30, AX31, AY31 of the first survey and AY31, AY32 of the second. Cloud-optimised GeoTIFF in NZTM. | CC BY 4.0, Toitū Te Whenua Land Information New Zealand |
| [LINZ Shipping Lane 1 Multibeam 20m Depth Model (1999)](https://data.linz.govt.nz/layer/116628), surveys HS6 and HS15, 1999 to 2004 | Depth, slope and roughness across the middle of the bay: 39% of the sea | LINZ Data Service Exports API (`/services/api/v1.x/exports/`), layer 116628, cropped to the box, in its own UTM zone 60S. Needs a key that may create exports. | CC BY 4.0, Toitū Te Whenua Land Information New Zealand |
| [LINZ nautical chart data](https://data.linz.govt.nz/layer/50866), three scale bands | Depth elsewhere (34% of the sea), the land mask outside the LiDAR, survey dates, charted rock and seabed samples | LINZ Data Service WFS, `data.linz.govt.nz/services/wfs`, key sent in an `Authorization: key ...` header. Layer numbers below. | CC BY 4.0, Toitū Te Whenua Land Information New Zealand. Not to be used for navigation. |
| DOC Northland habitat map: Kerr, V.C. 2010, [Marine Habitat Map of Northland: Mangawhai to Ahipara](https://www.doc.govt.nz/documents/conservation/marine-and-coastal/northland-marine-habitat-map-report-1.pdf), version 1 | Bottom type where the chart says nothing | `seasketch.doc.govt.nz/arcgis/rest/services/National/NZMPASAG_Habitats_Northland_2009_201810/MapServer/0`, no key | **Licence not stated on the service.** Attributed to the Department of Conservation and the report's author. Worth confirming with DOC. |
| GEBCO 2020 | Background depth for water no chart covers. In this box that is no cells at all. | `api.opentopodata.org/v1/gebco2020`, no key, 100 points a call, one call a second | Public domain; GEBCO Compilation Group (2020) |

Chart layer numbers, by scale band (1:4k to 1:22k, 1:22k to 1:90k, 1:90k to 1:350k):

| Layer | Finest | Middle | Coarsest |
|---|---|---|---|
| Sounding points | 50858 | 50866 | 50506 |
| Depth contours | 50672 | 50554 | 50448 |
| Depth areas | 50671 | 50553 | 50447 |
| Land areas | 50691 | 50569 | 50461 |
| Quality of data (survey dates, zone of confidence) | 50707 | 50584 | 50476 |
| Seabed area polygons | 50734 | 50603 | 50496 |
| Seabed area points (samples) | 50733 | 50602 | 50495 |
| Underwater and awash rocks | 50755 | 50626 | 50513 |

Things to know about these:

- **Vertical datums differ and are reconciled in the build.** LiDAR is on NZVD2016; charts and the multibeam model are on chart datum; GEBCO is on mean sea level. Chart datum at Marsden Point is 1.746 m below NZVD2016. The derivation and its check are in [seabed.md](seabed.md).
- **The LiDAR goes deep.** It covers about 276 km² of sea in the box and reaches 40 m below chart datum, far beyond the shallow strip the first probe reported. It agrees with charted soundings to about half a metre at every depth that could be checked.
- **Only the 20 m multibeam model can be downloaded.** The index (layer 122710) also lists a 10 m surface for HS15, but the surfaces in that index are supplied on request by email to `hydro@linz.govt.nz`, not through the data service.
- **How old the depths are.** After the LiDAR and multibeam, about 26% of the sea rests on chart surveys since 1990 (nearly all a 2010 survey around the Hen and Chickens) and about 8% on surveys of 1955 to 1962. The earlier note that most of Bream Bay rests on 1962 surveys described the chart alone; the 2025 LiDAR and the multibeam model now cover most of that water.
- **The habitat map does not tell sand from mud over most of the bay.** About 77,000 of the 103,000 sea cells are "soft sediments" in it. The site shows that as its own class.
- **The `verdat` (vertical datum) attribute on chart features is empty.** The datum comes from LINZ's description of its charts, not from the data.
- **The LINZ key** is a 32-character API key made under your profile at data.linz.govt.nz. It needs query access for WFS and the `exports:write` scope for the multibeam export.

## In use (stage 2c, relief and rough ground)

Fetched once by `scripts/build_relief.py`, into the same cache, on 28 November 2026. The archives and the layer built from it are committed under `web/public/tiles/` and `web/public/seabed/`. The multibeam relief comes from the multibeam model above. Method in [seabed.md](seabed.md).

| Source | Used for | Access | Licence and attribution |
|---|---|---|---|
| [LINZ coastal LiDAR](https://registry.opendata.aws/nz-coastal/) at 2 m, the same two surveys of March 2025 | Shaded relief and rough ground: 270 km² of sea | The same public bucket, no key: `.../<region>/<survey>/dem_2m/2193/<tile>.tiff`. The same five sheets. | CC BY 4.0, Toitū Te Whenua Land Information New Zealand |

The `dem_2m` listing, probed on 27 November 2026:

| Survey | Sheet | Size | Used |
|---|---|---|---|
| `northland/whangarei-to-bream-bay_2025` | AX30 | 26.5 MB | yes |
| | AX31 | 43.4 MB | yes |
| | AY31 | 21.5 MB | yes |
| `auckland/mangawhai-to-snells_2025` | AY31 | 29.2 MB | yes |
| | AY32 | 8.6 MB | yes |
| | AZ32 | 13.9 MB | no: its north edge is at 5,982,000 N, and the grid ends at 6,001,200 N |

As fetched on 28 November 2026, each sheet is 12,000 by 18,000 cells of 2 m (24 by 36 km), 32-bit floating point with -9999 for no data, LERC-compressed in 512-cell blocks with overviews, in EPSG:2193, and on the same lattice as the 100 m grid, so nothing is resampled. Heights are on NZVD2016, like the 10 m sheets. The five come to 129 MB on disk; laid out in memory at once they would be 1.5 GB, so the build reads them in blocks.

## Verified for later stages

### Seabed and depth

| Source | What it gives | Access | Status |
|---|---|---|---|
| LINZ coastal LiDAR, 1 m grid | The same surveys as above at finer resolution still | Same bucket, `dem_1m` | probed. Not needed: the 2 m grid already fills the map's closest view, where a pixel is 1.9 m. CC BY 4.0. |
| LINZ multibeam surface, HS15 at 10 m | A finer surface for the inshore part of the shipping lane | By email request to LINZ, quoting the id from index layer 122710 | read. Not requested. |
| LINZ chart layers not used yet | Wrecks 50633, obstructions 50586/50587, cables 50546, restricted areas 50598 | LINZ Data Service WFS; needs the key | probed. CC BY 4.0. |
| LINZ survey index | Which survey each depth comes from | Layer 53388 | probed. The chart's own "quality of data" layers carry the same dates and were used instead. |
| NIWA 250 m bathymetry | National depth grid | NIWA download and image service | failed (HTTP 403 and 500). |

### Ocean

| Source | What it gives | Access | Status |
|---|---|---|---|
| MUR sea surface temperature | Daily, 0.01° grid, about two days behind | `coastwatch.pfeg.noaa.gov/erddap/griddap/jplMURSST41` | probed. Gaps at some cells in the harbour mouth. Its real detail is coarser than its grid, so use it as a seasonal signal, not for fronts. |
| Mangōpare fishing-gear sensors | Temperature at depth, from sensors on commercial gear | `erddap.emodnet-physics.eu/erddap/tabledap/moanaproject` | probed. 13,109 readings in the box, September 2022 to November 2026. CC BY 4.0. Position precision unchecked. Use for bottom temperature; do not plot positions, which would show individual fishers' marks. |
| NRC Hilltop | Ruakaka and Hatea river flow; Marsden Point water level since 1989 and harbour water temperature; a coastal water-quality buoy | `http://hilltop.nrc.govt.nz/data.hts` (plain HTTP only) | probed. Licence not stated. |
| Leigh Marine Laboratory sea temperature | The sea at 9 am in under 2 m on the open coast at Leigh, about 53 km south-east of the harbour entrance, daily since 1 January 1967 | A dataset on the University of Auckland's figshare, `doi.org/10.17608/k6.auckland.24773262.v2` (Shears, Evans and Atkins 2023): three CSV files, of which the infilled daily one is 614 kB | read (5 December 2026, the infilled daily file, by hand). CC BY 4.0. The file ends on 29 January 2024 and is brought up to date from time to time, so it is a record to check against, not a feed. Not this bay. Used once, to place the two temperatures of the catch forecast's cold-water factor ([habitat.md](habitat.md#the-two-temperatures-against-a-shore-thermometer)); nothing is fetched from it by the pipeline and the file is not in the repository. |
| VIIRS chlorophyll | About 4 km, ten days behind | NOAA CoastWatch ERDDAP `noaacwN20VIIRSchlaDaily` | probed. Too coarse to matter much here. |
| Copernicus Marine | Global physics forecast, 1/12° | `copernicusmarine` Python toolbox, free account | read. |
| Moana ocean hindcast | 5 km New Zealand hindcast, about 28 years | THREDDS at `thredds.moanaproject.org` | failed (timed out). Non-commercial licence. |

Nobody publishes tidal currents for the harbour entrance. That gap is what the cluster stage is for. One day's measurements on a bank inside the harbour are published (above, "On trial: tidal currents").

**A better water temperature for the catch forecast** (written 5 December 2026; none of these was added, and none was probed again for this). The forecast reads Open-Meteo's forecast figure, described under "In use". The rule it serves is about shallow water going cold, and the fish are on the bottom, so the figure is wrong in kind twice over: it is the surface, and it is the open bay. Of the three sources above:

1. **NRC Hilltop's harbour water temperature would help most**, because it is the only one measured in shallow, enclosed water, which cools faster and further than the bay and is where the rule bites. It is also measured, not modelled. Against it: no licence is stated, so it cannot be republished or even relied on without asking the council; it is plain HTTP; and which sites, what depth and how long a record have not been checked. Ask the council first.
2. **The Mangōpare sensors are the only temperature at the bottom**, which is what a snapper is in. Against them: the readings are wherever and whenever commercial gear was set, so they are no daily feed. Their best use is to learn, once, how far the bottom in 10 to 40 m runs behind the surface figure in each season, and so whether the two temperatures the factor uses (15.2 and 17.3 °C) sit in the right place. CC BY 4.0. Positions must not be plotted.
3. **MUR would help least.** It is measured and its grid is finer, but it is the same kind of figure as the one in use: the surface, with real detail coarser than its grid and gaps at the harbour mouth. Its use is as a check that the forecast model's figure is near what a satellite saw.

The Leigh record is not a fourth candidate: it stops in January 2024 and is 53 km away. Its use was to show what a shore thermometer does to the factor. By it the water is under 17.3 °C until about 26 November in a usual year, some three weeks after the forecast's figure crossed that in 2026, and a usual August (14.1 °C) is colder than the 15.2 °C at which the factor is at full strength. So taking up a measured shore or harbour temperature would not only change the figure: it would make the factor act for longer each spring, and the two temperatures would have to be looked at again with it.

A measured source knows nothing of the days ahead, and the index runs seven days. So any of these would set today's figure, with the forecast's own change from today carrying it forward. That is a suggestion, not a design.

### Fish

| Source | What it gives | Access | Status |
|---|---|---|---|
| OBIS | About 6,200 fish records in the box. For snapper, 3,650: 3,544 from the Ministry for Primary Industries tag database (mostly one programme in November and December 1993, positions to the nearest minute of arc, with depth and length), 90 research trawl tows with depth and catch weight (1901, then 1965 to 2017), and a few diver survey sites | `api.obis.org/v3/occurrence?geometry=<WKT>` | **in use** to test the habitat index, reduced to one row per place and time ([habitat.md](habitat.md)). Search snapper as *Pagrus auratus*; *Chrysophrys auratus* returns nothing. CC BY 4.0 (the 1901 trawl is CC0). Only tows that caught snapper are fetched so far. |
| iNaturalist | 913 fish observations, 802 research grade, mostly since 2020, median accuracy 54 m. For snapper (`taxon_id=530886`), 36 research grade | `api.inaturalist.org/v1/observations` with a bounding box and `taxon_id=47178` (all ray-finned fish) | **in use** for snapper: the 7 observations under CC0 or CC BY with a position good to 200 m. The 23 under CC BY-NC are not copied. Biased to what divers and shore walkers see. |
| Stephenson et al. 2023 fish atlas | Modelled distributions: reef fish on a 250 m grid (50 MB), demersal fish on 1 km (1.8 GB), with uncertainty | [Zenodo 7083642](https://zenodo.org/records/7083642) | probed (record). CC BY 4.0. Not fetched. Its paper does not say which predictors mattered for snapper. Whether its snapper layer is useful at this scale is unchecked. |
| Published studies of snapper | Where snapper live by depth, season, bottom and distance from reef: trawl survey reports, baited-camera counts, acoustic tagging | Fisheries New Zealand and NIWA reports, journal papers | **in use**: the habitat index is built from them. Each is cited, with how much of it was read, in [`snapper.toml`](../src/breamfish/species/snapper.toml) and on the site's methods page. |
| Fisheries New Zealand catch data | Commercial catch by statistical area | Areas 003 (about 14,300 km²) and 005 (about 2,660 km²) cover the box | probed (boundaries). Far too coarse to place fish within the bay. |
| Recreational surveys | National Panel Survey, boat-ramp interviews and cameras | PDF reports only | read. No data at bay scale. |
| Photographs on fishing pages | Where and when a picture was taken, if the file still says | Fetch the original files from club, charter and report pages whose terms allow it | not probed. How many keep a position is unknown. Social platforms strip it from the copies they show (read). Google's Custom Search JSON API, the only sanctioned route to its image search, is closed to new customers and ends on 1 January 2027 (read, 27 November 2026). See [roadmap.md](roadmap.md). |
| Global Fishing Watch | AIS fishing effort at about 0.01° | API needs a free token; CC BY-NC | read. Inshore vessels here mostly carry no AIS, so expect little. |

**There is no public fine-scale record of where fish are caught in this bay.** That is why the first fish layer is a habitat index tested against the sparse points above.

### Rules

| Item | Source | Status |
|---|---|---|
| Whangārei Harbour Marine Reserve (Motukaroro 26 ha, Waikaraka 210.5 ha), no-take | DOC feature service, in use | probed |
| Shellfish closure on Mair and Marsden Banks, 29 June 2026 to 28 June 2028 | Gazette notice 2026-sl3443 | read. Closure polygons were not obtainable: the MPI map server timed out. |
| Bag and size limits | MPI web pages and the NZ Fishing Rules app | read. No machine-readable feed exists, so the site links to the rules and does not restate them. |

### Evidence on popular beliefs

- Solunar tables failed a direct test of predicting catch ([Quigley 2023](https://link.springer.com/article/10.1007/s42452-023-05379-8)).
- A New Zealand snapper diary study found only weak lunar effects (Marine Ecology Progress Series 151:219), and moon phase is hard to separate from tide strength.
- No published support was found for barometric pressure.
- The often-quoted 18 °C for snapper comes from year-class strength, not a spawning trigger; first spawning was observed at 14.8 to 15.6 °C. See Parsons et al. 2014, [doi:10.1080/00288330.2014.892013](https://doi.org/10.1080/00288330.2014.892013).
