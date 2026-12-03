# Boats seen from space

A map layer, on trial since 28 November 2026: where boats were seen in Bream Bay in
Sentinel-2 satellite pictures, in 1 km squares, for all passes, weekends and holidays,
and weekdays. It says where people take their boats. It is not a count of fish and not
a forecast, and many of the boats it sees are on their way somewhere.

## How it is made

The count runs on the vhpc cluster, by hand. The scripts and the full account are in the
cluster repository (`ansible/playbooks/files/boats/`, and "Counting boats from
Sentinel-2" in its `docs/runbook.md`). In short:

1. **Scenes.** Every Sentinel-2 L2A picture of tile 60HTF with less than 60% cloud, from
   the public archive on AWS through the Earth Search catalogue: 408, from July 2017 to
   November 2026. The satellites pass at about 11:25 New Zealand time.
2. **Candidates.** On clear open water at least 200 m from shore (the scene's own
   classification), spots brighter in near-infrared than the water around them. A
   picture 640 m across is cut around each one. CPU nodes, one scene per job.
3. **Labels.** An open-weights vision model, Qwen3-VL-8B (FP8, Apache 2.0), on the
   cluster's NVIDIA L4, is shown six labelled pictures and then asked of each candidate
   whether it is a boat, cloud, a wave or something else. 47,378 pictures took 1 h 27 min.
4. **Checks.** The model's boat answers are kept only where five checks also pass:
   - the bright spot covers at least 3 pixels (a wake does; most whitecaps do not);
   - its near-infrared peak is at least 0.06 (thin cloud puffs are dimmer);
   - no candidate the model called cloud lies within 1 km in the same picture;
   - the picture has no more than 0.11 candidates per clear 250 m square (rougher seas
     or broken cloud: 75 pictures are left out whole);
   - the 250 m square does not hold a candidate on more than 15% of its clear passes
     (moorings, rocks, buoys).
5. **Squares.** For each 1 km square, the boats seen and the passes on which it was
   clear, for each group of passes. A square clear on fewer than 10 passes on average is
   left off. `boats-map.py` writes this as `site.json` and publishes it to the cluster's
   public results container under `boats/site.json`.
6. **The site's files.** `scripts/build_boats.py` here reads that file, refuses one that
   does not add up, puts each square in a colour band by boats per 100 clear passes
   (up to 1.5, 1.5 to 3, 3 to 6, 6 to 12, over 12; grey for none seen), and writes
   `web/public/boats/boats.geojson` and `manifest.json`. The site draws what is in them
   and works nothing out.

## How well it finds boats

The checks were set by looking at random samples of the boats kept, by eye. This was done
by Claude, the AI assistant that built the count, not by a person.

| Sample of 60 | Certain boat | Likely boat | Cloud or rock | Can't tell |
|---|---|---|---|---|
| The model alone (only its faintest candidates left out) | 11 | 13 | 11 | 25 |
| With the first three checks | 25 | 12 | 15 | 8 |
| With all five: a fresh sample, not used to set them | 34 | 18 | 3 | 5 |

"Certain" means a hull or a wake can be seen; "likely" is a lone bright spot on open
water, which is how a small boat at rest looks at 10 m. So something like 85% of what the
layer counts are boats, and about half are certainly boats. The figures come from 60
pictures each, so they are rough.

Two signs that what is left is mostly boats, apart from the sample: weekends and holidays
have 9.0 boats a pass and weekdays 5.0, and the busiest passes are summer holidays
(3 January 2021, 4 January 2019, 28 December 2024) and Labour Weekend 2019. The model
alone had put rough winter days at the top.

## What it cannot tell you

- Every picture is taken at about 11:25. Dawn, dusk and night are not in it.
- At 10 m a boat is mostly seen by its wake, so boats at anchor or drifting, which is how
  most people fish, are counted less often than boats under way.
- The busiest squares are the harbour channel from Marsden Cove out past the entrance:
  traffic, not fishing.
- Rough and cloudy days are left out, so this is where boats are on fine days.
- Moorings are left out on purpose.
- Most open-water squares hold a few boats in nine years. The pattern is broad; one or
  two boats between neighbouring squares means nothing.

## Rebuilding

When the count has been run again on the cluster:

```bash
uv run python scripts/build_boats.py <address of boats/site.json in the results container>
```

The address is the cluster's `tofu output results_base_url` followed by `boats/site.json`.
Review the diff of `web/public/boats/` and commit it.

## Better pictures

Planet's PlanetScope imagery has pixels of about 3 m, fine enough to show a boat at
anchor. A key for Planet's APIs arrived on 3 December 2026; nothing has been ordered yet.
`scripts/planet_search.py` asks what Planet holds of the bay and what the key may
download, without using quota:

```bash
uv run --env-file .env python scripts/planet_search.py   # PL_API_KEY=... in .env, never committed
```

What it found on 3 December 2026, for the study box:

- The plan is Planet's Education and Research Basic, to 30 November 2028. It allows
  PlanetScope only. SkySat pictures (0.8 m) exist for the bay but cannot be downloaded.
- It allows 3,000 km² of downloads a month. The whole study box is about 1,430 km², so
  the pictures to count have to be chosen, and clipped to where boats are.
- A picture can be downloaded about 30 days after it is taken.
- There is a PlanetScope picture on 306 to 361 days of each year since 2018, and one
  with 20% cloud or less on 140 to 245 of them. Sentinel-2 gave 408 pictures in nine years.
- The newest 250 clear pictures were all taken between 10:23 and 12:25 New Zealand time.
  So Planet adds days and detail, not other times of day: dawn, dusk and night are
  still not in it.

The first order was placed on 3 December 2026 with `scripts/planet_order.py`: the pass
of Sunday 11 January 2026 at 11:52, 98% clear, cut to the part of the box where the
Sentinel-2 count found most boats (west 174.42, south -36.00, east 174.64, north -35.80,
about 440 km²). `planet_order.py days` lists the days on which one satellite's clear
pictures cover that box: 15 between November 2025 and August 2026.

What those pictures show, judged by eye by Claude, the AI assistant that ordered them,
on 3 December 2026, and not yet counted by anything:

- Boats at rest are plain to see, as bright spots a few pixels across: some thirty in
  Urquharts Bay, most of them surely on moorings, and single boats on open water off
  Busby Head. Sentinel-2 mostly missed boats like these.
- Boats under way show their wakes, as before.
- The sandbanks and the channel show through the water in the shallows.
- Open water is patterned with slicks and sun glint, and the two pictures of the pass
  differ in brightness where they join. A count has to cope with both.
- The tide was rising, about 1.9 m at Marsden Point, between low water at 08:16 and
  high at 14:32. Every picture has its time, so boats can be set against the tide;
  they cannot be set against the time of day, which hardly varies.

Planet had charged no quota for the order when it was fetched; how an order is charged
is still to be seen.

The count would be run again on those pictures by the same steps. Planet's terms, as
the owner read them on 3 December 2026: under the education and research plan, things
made from the pictures (map tiles, counts) may be published in an application such as
this one; the files as ordered may not be handed on unaltered; and nothing may be used
commercially. So the ordered files stay out of this repo, and what is made from them
may go in.
