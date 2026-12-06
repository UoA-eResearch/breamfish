# The satellite picture and the aerial photo

The map has one photograph: the [aerial photo](#the-aerial-photo), flown from a plane, under "Also show" in the layer picker. It is on trial, off until asked for, and nothing is worked out from it.

Until 6 December 2026 there was a second, a satellite picture of one day, chosen from the same switch. The owner retired it from the map that day: the two showed the same things, and the aerial photo is about three times as sharp and looks better. How it was made is kept below, with how to bring it back.

## The satellite picture

**Retired from the map on 6 December 2026.** `web/public/tiles/imagery.pmtiles` (6.6 MB), `web/public/imagery/manifest.json`, `ImageryManifest` in `web/src/data.ts` and the map's code for it were removed; `scripts/build_imagery.py` and `scripts/imagery/` stay, and the aerial build uses `tiles.py` and `tone.py` from there. To bring it back: run the build as below, which writes the archive and its manifest again, then restore the type and the map's choice from the commit before the retirement (`git log -- web/public/tiles/imagery.pmtiles`), and the test `test_the_committed_archive_is_the_one_the_manifest_describes` in `tests/test_imagery.py` checks the two match again. What follows describes it as it was.

On trial. The map could show a photograph of the bay taken from space, as its own layer, off until asked for. It is one moment: Sunday 11 January 2026 at 11:52 in the morning, New Zealand time, a clear day, on a rising tide a little past half way (LINZ predicted low water of 0.9 m at 08:16 and high water of 2.5 m at 14:32 at Marsden Point). It is there because sandbanks, channels and weed beds show through shallow water, and the depth colours do not show them.

It is a picture, not a measurement. Nothing on the site is worked out from it: not the depth, the bottom type or the habitat index.

### Where it comes from

[Planet](https://www.planet.com)'s PlanetScope satellites photograph the bay most days at about 3 m to a pixel. The owner has a key under Planet's Education and Research Program (3 December 2026): PlanetScope only, 3,000 km² of downloads a month, each picture about 30 days after it is taken. `scripts/planet_search.py` asks what is there and `scripts/planet_order.py` orders a day and fetches it into `data/planet/raw/`, which is never committed.

The plan has terms of its own, behind a login. The owner read them on 3 December 2026; they were not read by whoever wrote this page, so what follows is the owner's reading.

- **Publishing.** Things made from the pictures may be published non-commercially with credit to Planet, and this site counts as publication of the kind the terms allow: the equivalent of a digital research journal. The files as ordered may not be handed on, so only the tiles are committed.
- **The credit**, from section 5 of those terms, has two parts:
  - On or beside the picture, clearly: `Imagery © 20xx Planet Labs`, with the year the picture was taken. The map shows "Imagery © 2026 Planet Labs" in its bottom corner for as long as the layer is on, and again in the note under the layer's switch.
  - Among the publication's sources: `Planet Team (20xx). Planet Application Program Interface: In Space for Life on Earth. San Francisco, CA. https://api.planet.com.` It is in the list of sources in About. The terms write this year only as "20xx"; the year the picture was taken is used (judgement; it is also the year it went up).

Both lines are in the manifest (`credit`, `citation`), written by the build from the picture's own date.

Planet's public terms ([planet.com/terms-of-use](https://www.planet.com/terms-of-use/), read 3 December 2026), which are for its customers in general, say applications must not contain the source imagery in a form that can be taken out again, and forbid tile grabbing. The plan's own terms are what apply here. If less detail is ever wanted, `--max-zoom 15` builds the tiles a little coarser than the picture and `--max-zoom 14` at about a third of its detail.

### How it is made

`scripts/build_imagery.py`, run by hand, with `scripts/imagery/` beside it. It reads the eight-band surface reflectance pictures of one pass and writes one archive of map tiles and one manifest.

1. **Read.** Red, green and blue are bands 6, 4 and 2; near infrared (band 8) tells water from land. The pictures of a pass share a projection (UTM zone 60 south) and a 3 m pixel grid, so they are laid side by side with no resampling. The build stops if they do not.
2. **Join** (`mosaic.py`). A pass comes as several pictures that follow one another along the track and overlap by about 4 km. Where two overlap, each counts in proportion to its distance from its own edge, so one fades into the next across the whole overlap and neither ends at a line.
3. **Level the step** (`mosaic.py`). On 11 January the pictures agree where they overlap: over water the middle difference in green and in blue is nothing, and in red it is 8 to 19 of the files' ten-thousandths of reflectance, which the fade takes care of. The line across the water that the eye sees is inside the northern picture: about 200 m north of where the southern one begins, green and blue drop by about 13% over water that is bright with sediment near the Ruakaka shore, across 4 km, and not at all further out. It is where the camera's own frames are joined. So near every line where one picture's edge lies inside another, the build looks for a step on the water, 250 columns at a time, tells it from a slope, and where four or more blocks in a row have one, takes it out: half added on one side, half taken off the other, fading to nothing over 1.8 km. Land is not touched. The manifest lists what was levelled.
4. **Stretch** (`tone.py`). Land reflects ten times what deep water does. Brightness (the mean of the three colours) goes through a curve that is steep at the dark end and flat at the bright end, and each colour is scaled by what the curve did to brightness. A bank a little brighter than the channel beside it comes out clearly brighter and stays the colour it was; the beaches do not burn out. The three numbers of the curve are judgement, set by eye on this picture.
5. **Tiles** (`tiles.py`, with the relief's `scripts/seabed/tiles.py`). Web Mercator, 256 pixels, zoom 9 to 16. At zoom 15 a pixel is 3.9 m on the ground here, coarser than the satellite's 3 m, so stopping there throws some of the picture away; at zoom 16 it is 1.9 m, which keeps all of it. So 16 is the last: the first zoom that is no coarser than the picture, and nothing past it would add anything. Coarser zooms are means of the four pixels under each. Tiles are WebP at quality 80, see-through outside the picture. 2,597 tiles, 6.6 MB, of which zoom 16 is two thirds.

The map (`web/src/map.ts`) reads the archive through the same `pmtiles` protocol as the basemap and the relief, from this site and nowhere else. It draws the picture over the basemap's land and water and under its names, so the picture also covers whatever colours the water while it is on; the depth contours are lifted over it. Nothing of it is fetched until the layer is switched on. It is off to begin with because it covers the water's colouring inside its edges, and the snapper habitat index reaches further than the picture does: the two together, one ending at a straight line across the other, are confusing (the owner's decision, 3 December 2026).

The map library picks a tile's zoom so that one tile pixel fills one CSS pixel. Most phones and many laptops have two or more real pixels to each CSS pixel, and there a photograph would be drawn at half the detail the screen could show: at the zoom where a zoom-16 tile pixel would meet a screen pixel, the map would be reading zoom 15. So on those screens the map is told the tiles are half their size, and it reads one zoom deeper (`showPicture` in `web/src/map.ts`). Past zoom 16 there is nothing finer to read: the satellite's pixels are 3 m, and closer in they are simply drawn larger.

### What it cannot tell you

- **It is one moment, eleven months old when it went up.** Sandbanks and channels move. The tide was a little past half way up, so banks that dry at low water are under water in it. It says nothing about the water today.
- **Bright and dark streaks on open water are the surface, not the bottom.** The sun was 65° up. The pale water is most likely sunlight off ripples and the dark curling lines slicks where the surface is smooth; either way they are the surface. The bottom shows only in shallow water, and how deep that reaches has not been measured against the depth grid. Nothing has been done to take the glint out.
- **A little of the step is left.** About 270 m south of the step that was levelled there is a second, smaller one over part of the same stretch (about 30 in green, on water reading 370). It is too short for the build to take as a step, and is still there if you look for it.
- **Boats and their wakes show in odd colours.** The satellite takes its colours a moment apart, so anything moving is drawn as a red, a green and a blue streak.
- **It stops short of the whole map.** The order covers 174.42° to 174.64° east and 36.00° to 35.80° south, 441 km²: the harbour entrance, Urquharts Bay and the northern two thirds of Bream Bay. The Hen and Chickens and the south of the bay are outside it.
- **Position.** Planet places these pictures with ground control; against the basemap's roads and the marina's outline at the closest zoom nothing is out by more than a pixel or two (checked by eye, 3 December 2026). That is a few metres, not a survey.

### Rebuilding, or another day

```bash
uv run --env-file .env python scripts/planet_order.py days         # which days are usable
uv run python scripts/build_imagery.py data/planet/raw/ORDER/PSScene
```

It prints the size of the archive. `--quality` and `--max-zoom` trade size for detail: for this pass, 6.6 MB as built (zoom 16, quality 80), 4.4 MB at quality 65, about 2.2 MB with `--max-zoom 15` and about 0.8 MB with `--max-zoom 14`. Commit `web/public/tiles/imagery.pmtiles` and `web/public/imagery/manifest.json` together; `tests/test_imagery.py` fails if they do not match. A rebuild whose bytes change adds its size to the repository's history again, so say what it will add before committing one.

The step-finding numbers in `mosaic.py` were set on one pass. Another day's pass may show its seam somewhere else or not at all: read the build's output, and look at the picture.

## The aerial photo

On trial. The *Aerial photo* switch, under "Also show" in the layer picker, shows a photograph taken from a plane: LINZ's aerial survey of Northland, flown between November 2023 and March 2025 at 0.3 m to a pixel. A boat ramp, a reef edge at low water and the line where sand meets weed can be told apart in it, which the satellite's 3 m pixels do not allow. It is not one day: it is many flights over two summers, joined by the people who made it.

It is a picture, not a measurement. Nothing on the site is worked out from it.

### Where it comes from

LINZ publishes its aerial surveys as open files in a public catalogue ([registry.opendata.aws/nz-imagery](https://registry.opendata.aws/nz-imagery/); the catalogue is in the STAC form). The survey used is **Northland 0.3m Rural Aerial Photos (2023-2025)**, whose own entry is [collection.json](https://nz-imagery.s3-ap-southeast-2.amazonaws.com/northland/northland_2023-2024_0.3m/rgb/2193/collection.json). Read on 4 December 2026, that entry says:

- **Licence:** `CC-BY-4.0`.
- **Who:** Toitū Te Whenua Land Information New Zealand hosts and processed it, Landpro made it, and the **National Institute of Water and Atmospheric Research** is its licensor.
- **Flown:** between 12 November 2023 and 24 March 2025. A sheet does not say which day it was flown, so the map can only give the two months.
- **Sheets:** 1,904, each 2.4 km by 3.6 km, in New Zealand Transverse Mercator. 109 of them touch the site's frame.

**The credit** is LINZ's own wording, from its page [Attributing elevation or aerial imagery data](https://www.linz.govt.nz/products-services/data/licensing-and-using-data/attributing-elevation-or-aerial-imagery-data) (read 4 December 2026). For a web application it gives the short form `Sourced from LINZ. CC BY 4.0`, linked to that page, and that page's table names this survey's licensor as the National Institute of Water and Atmospheric Research, as the catalogue does. So:

- On the map, for as long as the layer is on: "Sourced from LINZ. CC BY 4.0", linked to LINZ's page.
- In the note under the switch: the same, followed by "licensed by National Institute of Water and Atmospheric Research".
- In About, among the sources: LINZ's long form, "Sourced from the LINZ Data Service and licensed by National Institute of Water and Atmospheric Research for re-use under the Creative Commons Attribution 4.0 International licence", linked to the same page.

The credit, its link, the licence and the licensor are in the manifest, written by the build from the catalogue. The build stops if the catalogue names another licence or no licensor.

### How it is made

`scripts/build_aerial.py`, run by hand, with `scripts/imagery/aerial.py` beside it. It needs no key.

1. **Choose the sheets.** A sheet's name gives its place (`AX31_5000_0703` is row 7, column 3 of the 1:5,000 sheets inside the 1:50,000 sheet AX31), so the sheets in the frame are found by arithmetic, without opening 1,904 files. The frame is the seabed grid's. The figures of that arithmetic were worked out here from two sheets' own georeferencing, not read from a published description, so every sheet fetched is checked: the build stops if a sheet is not where its name says.
2. **Read each sheet at 0.6 m.** A sheet holds coarser copies of itself. The finest tile pixel the map reads is 0.97 m, so the 0.6 m copy is the coarsest that is still finer than the tiles; the full 0.3 m would be four times the download for nothing the map could show. Only that copy is fetched, by ranged requests, and kept without loss under `--raw` (3.5 GB for the 109 sheets). Because a sheet is read in part, LINZ's checksum of the whole file is not checked.
3. **Tiles** (`scripts/imagery/tiles.py` and the relief's `scripts/seabed/tiles.py`, as for the satellite picture). Web Mercator, 256 pixels, cubic resampling, zoom 9 to 17. The sheets are joined a zoom-13 square at a time, each square with a margin, so no tile shows a seam at a sheet's edge and the squares can be worked in parallel. Coarser zooms are means of the four pixels under each. Tiles are WebP, see-through where nothing was flown.

**The zooms.** The plan said zoom 10 to 17. The archive starts at 9 instead, as the relief and the satellite picture do: the map's widest view on a plain screen reads zoom 9, and a layer with no tiles there draws nothing at all. Zoom 9 and 10 together are 8 tiles and 15 kB. Zoom 17 is the finest the map reads (its closest view is zoom 15.5, and a screen with two real pixels to a CSS pixel reads deeper). One zoom more, at 0.5 m to a pixel, would make the archive about four times the size; the survey's own 0.3 m is past that again.

**The size, measured** on the whole frame (4 December 2026): 19,240 tiles, 845 km² of picture in a frame of 1,482 km².

| WebP quality | Archive |
|---|---|
| 70 | 97.8 MB |
| **80** (chosen, the same as the satellite picture) | **134.9 MB** |
| 90 | 238.6 MB |

At quality 80, zoom 17 is 97 MB of it and zoom 16 another 28 MB. `--max-zoom 16` would give about 38 MB at 1.9 m to a pixel.

**The time, measured.** On the cluster, as a job of 8 cores (4 December 2026): 4 minutes 32 seconds in all, 139 seconds of it fetching the 109 sheets and 126 making the tiles, with 6.1 GB of memory at the most. On a 12-core laptop with 8 workers: 54 seconds to fetch and 88 to make the tiles. A trial of six sheets around the harbour entrance (`--sheets`) took under 15 seconds to fetch and under 15 to build, and made 6.3 MB.

### How it reaches the map

The archive is too large to commit, so it does not come with the site's code.

1. **Built once, and published.** The build writes `aerial_<version>.pmtiles` and `aerial.json`. The version is the first twelve characters of the archive's SHA-256, so a name never changes what it holds. Both are put where the web server can fetch them: the cluster's public results container.
2. **Fetched by the web server.** `breamfish aerial` (`src/breamfish/aerial.py`, standard library only) runs once a day. It reads the manifest from the address in `BREAMFISH_AERIAL_URL`, and fetches the archive only when the server does not already hold that file, whole and with the right SHA-256. It checks the length, the SHA-256 and that the file is a PMTiles archive before it puts it in place, writes the manifest the page reads last, and keeps the archive before this one. Anything wrong (no answer, a wrong hash, a short file, a manifest that does not hold together, a disk too full) leaves what was there.
3. **Served by this site.** nginx serves the archive from `/aerial/` with ranged requests, and the page reads `/data/aerial.json` to learn its name. The browser calls nobody else.

With no address the command does nothing, `aerial.json` does not exist, and the map offers no photo. The same is true while the cluster is down or before the first fetch: the site never depends on it. `status.json` lists the archive as `cluster_aerial`, optional.

### What it cannot tell you

- **It is no one day.** The flights span sixteen months. Two sheets side by side may have been flown months apart, at different tides and in different light, and the join may show on the water.
- **It is not the water now.** Sandbanks and channels move; the youngest of it was nearly two years old when it went up.
- **The tide is not known.** No sheet gives its day or hour, so a bank that shows may be one that dries or one that is always covered.
- **Open water was not flown.** The survey follows the land. The shore, the harbour and the islands are there; the middle of the bay is empty, and the map shows what was under the photo there.
- **Sunlight and waves.** Glint, swell and breaking water are the surface, not the bottom, as in the satellite picture.
- **Position** is LINZ's, and has not been checked here. In the preview the harbour entrance sits under the basemap's place names where it should, and no more than that was looked at.

### Building it again

```bash
uv run python scripts/build_aerial.py --sheets AX31_5000_0602 AX31_5000_0603 AX31_5000_0702 AX31_5000_0703 AX31_5000_0801 AX31_5000_1010 --out data/aerial/trial   # a trial: six sheets, 6.3 MB
uv run python scripts/build_aerial.py     # the whole frame: writes data/aerial/build/
```

To see a build in the local preview, install it the way the server does, then run the app:

```bash
BREAMFISH_AERIAL_URL="file://$PWD/data/aerial/trial/aerial.json" uv run breamfish aerial
```

On the cluster, as the `breamfish` account, in `/project/breamfish/aerial`. It has no `uv`, so the three libraries go in an environment of their own. Look at the queue first: the job asks for 8 cores, never a whole node.

```bash
git clone --depth 1 https://github.com/UoA-eResearch/breamfish.git code   # or copy scripts/ there: the cluster's reach to GitHub was not checked
/bin/python3.12 -m venv venv && venv/bin/pip install numpy rasterio pmtiles
squeue
sbatch -p compute -c 8 --mem=16G -t 02:00:00 -J aerial -o build-%j.out --wrap "venv/bin/python code/scripts/build_aerial.py --raw raw --out build --workers 8"
```

Then publish the archive first and the manifest last, so the manifest never names a file that is not there:

```bash
/opt/apps/breamfish/bin/vhpc-publish build/aerial_VERSION.pmtiles aerial/aerial_VERSION.pmtiles
/opt/apps/breamfish/bin/vhpc-publish build/aerial.json aerial/aerial.json
```

**As built and published** (4 December 2026, job 570): `aerial_62e738b015d8.pmtiles`, 134,877,280 bytes, 19,240 tiles, with its manifest at `https://object-store.rc.nectar.org.au/v1/AUTH_f63e362d57f7476ebd137e6ccd29d940/vhpc-breamfish/aerial/aerial.json`. It was checked there (its SHA-256 against its name, and tiles read at Marsden Point and Taranga), and then fetched from that address with `breamfish aerial` on a development machine, which took 18 seconds and accepted it. It is the same size to the byte as the laptop's build and has a different SHA-256, so a rebuild is a new version even when nothing has changed. The kept sheets (3.3 GB) are in `/project/breamfish/aerial/raw`; a second run there fetches nothing. The server side is in [runbook.md](runbook.md).
