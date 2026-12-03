# The satellite picture

On trial. The map can show a photograph of the bay taken from space, as its own layer, off until asked for. It is one moment: Sunday 11 January 2026 at 11:52 in the morning, New Zealand time, a clear day, on a rising tide a little past half way (LINZ predicted low water of 0.9 m at 08:16 and high water of 2.5 m at 14:32 at Marsden Point). It is there because sandbanks, channels and weed beds show through shallow water, and the depth colours do not show them.

It is a picture, not a measurement. Nothing on the site is worked out from it: not the depth, the bottom type or the habitat index.

## Where it comes from

[Planet](https://www.planet.com)'s PlanetScope satellites photograph the bay most days at about 3 m to a pixel. The owner has a key under Planet's Education and Research Program (3 December 2026): PlanetScope only, 3,000 km² of downloads a month, each picture about 30 days after it is taken. `scripts/planet_search.py` asks what is there and `scripts/planet_order.py` orders a day and fetches it into `data/planet/raw/`, which is never committed.

The plan has terms of its own, behind a login. The owner read them on 3 December 2026; they were not read by whoever wrote this page, so what follows is the owner's reading.

- **Publishing.** Things made from the pictures may be published non-commercially with credit to Planet, and this site counts as publication of the kind the terms allow: the equivalent of a digital research journal. The files as ordered may not be handed on, so only the tiles are committed.
- **The credit**, from section 5 of those terms, has two parts:
  - On or beside the picture, clearly: `Imagery © 20xx Planet Labs`, with the year the picture was taken. The map shows "Imagery © 2026 Planet Labs" in its bottom corner for as long as the layer is on, and again in the note under the layer's switch.
  - Among the publication's sources: `Planet Team (20xx). Planet Application Program Interface: In Space for Life on Earth. San Francisco, CA. https://api.planet.com.` It is in the list of sources in About. The terms write this year only as "20xx"; the year the picture was taken is used (judgement; it is also the year it went up).

Both lines are in the manifest (`credit`, `citation`), written by the build from the picture's own date.

Planet's public terms ([planet.com/terms-of-use](https://www.planet.com/terms-of-use/), read 3 December 2026), which are for its customers in general, say applications must not contain the source imagery in a form that can be taken out again, and forbid tile grabbing. The plan's own terms are what apply here. If less detail is ever wanted, `--max-zoom 15` builds the tiles a little coarser than the picture and `--max-zoom 14` at about a third of its detail.

## How it is made

`scripts/build_imagery.py`, run by hand, with `scripts/imagery/` beside it. It reads the eight-band surface reflectance pictures of one pass and writes one archive of map tiles and one manifest.

1. **Read.** Red, green and blue are bands 6, 4 and 2; near infrared (band 8) tells water from land. The pictures of a pass share a projection (UTM zone 60 south) and a 3 m pixel grid, so they are laid side by side with no resampling. The build stops if they do not.
2. **Join** (`mosaic.py`). A pass comes as several pictures that follow one another along the track and overlap by about 4 km. Where two overlap, each counts in proportion to its distance from its own edge, so one fades into the next across the whole overlap and neither ends at a line.
3. **Level the step** (`mosaic.py`). On 11 January the pictures agree where they overlap: over water the middle difference in green and in blue is nothing, and in red it is 8 to 19 of the files' ten-thousandths of reflectance, which the fade takes care of. The line across the water that the eye sees is inside the northern picture: about 200 m north of where the southern one begins, green and blue drop by about 13% over water that is bright with sediment near the Ruakaka shore, across 4 km, and not at all further out. It is where the camera's own frames are joined. So near every line where one picture's edge lies inside another, the build looks for a step on the water, 250 columns at a time, tells it from a slope, and where four or more blocks in a row have one, takes it out: half added on one side, half taken off the other, fading to nothing over 1.8 km. Land is not touched. The manifest lists what was levelled.
4. **Stretch** (`tone.py`). Land reflects ten times what deep water does. Brightness (the mean of the three colours) goes through a curve that is steep at the dark end and flat at the bright end, and each colour is scaled by what the curve did to brightness. A bank a little brighter than the channel beside it comes out clearly brighter and stays the colour it was; the beaches do not burn out. The three numbers of the curve are judgement, set by eye on this picture.
5. **Tiles** (`tiles.py`, with the relief's `scripts/seabed/tiles.py`). Web Mercator, 256 pixels, zoom 9 to 16. At zoom 15 a pixel is 3.9 m on the ground here, coarser than the satellite's 3 m, so stopping there throws some of the picture away; at zoom 16 it is 1.9 m, which keeps all of it. So 16 is the last: the first zoom that is no coarser than the picture, and nothing past it would add anything. Coarser zooms are means of the four pixels under each. Tiles are WebP at quality 80, see-through outside the picture. 2,597 tiles, 6.6 MB, of which zoom 16 is two thirds.

The map (`web/src/map.ts`) reads the archive through the same `pmtiles` protocol as the basemap and the relief, from this site and nowhere else. It draws the picture over the basemap's land and water and under its names, so the picture also covers whatever colours the water while it is on; the depth contours are lifted over it. Nothing of it is fetched until the layer is switched on. It is off to begin with because it covers the water's colouring inside its edges, and the snapper habitat index reaches further than the picture does: the two together, one ending at a straight line across the other, are confusing (the owner's decision, 3 December 2026).

The map library picks a tile's zoom so that one tile pixel fills one CSS pixel. Most phones and many laptops have two or more real pixels to each CSS pixel, and there a photograph would be drawn at half the detail the screen could show: at the zoom where a zoom-16 tile pixel would meet a screen pixel, the map would be reading zoom 15. So on those screens the map is told the tiles are half their size, and it reads one zoom deeper (`showPicture` in `web/src/map.ts`). Past zoom 16 there is nothing finer to read: the satellite's pixels are 3 m, and closer in they are simply drawn larger.

## What it cannot tell you

- **It is one moment, eleven months old when it went up.** Sandbanks and channels move. The tide was a little past half way up, so banks that dry at low water are under water in it. It says nothing about the water today.
- **Bright and dark streaks on open water are the surface, not the bottom.** The sun was 65° up. The pale water is most likely sunlight off ripples and the dark curling lines slicks where the surface is smooth; either way they are the surface. The bottom shows only in shallow water, and how deep that reaches has not been measured against the depth grid. Nothing has been done to take the glint out.
- **A little of the step is left.** About 270 m south of the step that was levelled there is a second, smaller one over part of the same stretch (about 30 in green, on water reading 370). It is too short for the build to take as a step, and is still there if you look for it.
- **Boats and their wakes show in odd colours.** The satellite takes its colours a moment apart, so anything moving is drawn as a red, a green and a blue streak.
- **It stops short of the whole map.** The order covers 174.42° to 174.64° east and 36.00° to 35.80° south, 441 km²: the harbour entrance, Urquharts Bay and the northern two thirds of Bream Bay. The Hen and Chickens and the south of the bay are outside it.
- **Position.** Planet places these pictures with ground control; against the basemap's roads and the marina's outline at the closest zoom nothing is out by more than a pixel or two (checked by eye, 3 December 2026). That is a few metres, not a survey.

## Rebuilding, or another day

```bash
uv run --env-file .env python scripts/planet_order.py days         # which days are usable
uv run python scripts/build_imagery.py data/planet/raw/ORDER/PSScene
```

It prints the size of the archive. `--quality` and `--max-zoom` trade size for detail: for this pass, 6.6 MB as built (zoom 16, quality 80), 4.4 MB at quality 65, about 2.2 MB with `--max-zoom 15` and about 0.8 MB with `--max-zoom 14`. Commit `web/public/tiles/imagery.pmtiles` and `web/public/imagery/manifest.json` together; `tests/test_imagery.py` fails if they do not match. A rebuild whose bytes change adds its size to the repository's history again, so say what it will add before committing one.

The step-finding numbers in `mosaic.py` were set on one pass. Another day's pass may show its seam somewhere else or not at all: read the build's output, and look at the picture.
