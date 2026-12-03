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

The pictures have since been counted, as a trial: see the next section. Planet's terms, as
the owner read them on 3 December 2026: under the education and research plan, things
made from the pictures (map tiles, counts) may be published in an application such as
this one; the files as ordered may not be handed on unaltered; and nothing may be used
commercially. So the ordered files stay out of this repo, and what is made from them
may go in.

## Counting boats in the 3 m pictures: a trial on one day

The question: does the count, changed for 3 m pixels, find boats at rest as well as
boats under way? On the one day ordered, it does. This is a trial with a written result.
The map layer is unchanged, and still made from Sentinel-2 alone.

Four more days and the Hen and Chickens were ordered afterwards and run through the
same rules, unchanged. On two of the four the rules held and on two they failed, both
times to sun glint: see [Four more days and the islands](#four-more-days-and-the-islands).
The count was then mended for what those days broke, and every day run again: see
[The count mended](#the-count-mended). One more day was then ordered and counted with
nothing changed, as the test: see [A fresh day](#a-fresh-day-sunday-5-july-2026). The
sections before those three describe 11 January alone, with the rules as they first
stood.

`scripts/planet_boats.py` is the trial. It ran on the three pictures of Sunday
11 January 2026, 11:52 New Zealand time, on 3 December 2026:

```bash
uv run python scripts/planet_boats.py scan data/planet/raw/<order>/PSScene data/planet/boats/2026-01-11
uv run python scripts/planet_boats.py compare data/planet/boats/2026-01-11
uv run python scripts/planet_boats.py tide data/cache/linz_marsden_point_2026.csv 2026-01-10T22:52:29Z
```

What it writes (every candidate with its measurements, and a small picture of each)
stays under `data/planet/`, which git ignores. The numbers below are from that run.

### What changed from the Sentinel-2 count

| Step | Sentinel-2, 10 m | PlanetScope, 3 m |
|---|---|---|
| Water | the scene's own classification | near-infrared under 0.06; anything brighter and larger than 3,600 m² is land. Planet gives a cloud mask but no map of water |
| Shore | 200 m from anything not water | 30 m: a mixed pixel is 3 m wide, and boats moor and anchor close in |
| Spots | brighter in near-infrared than the whole scene's water, by one figure | brighter than the water within about 100 m, by 6 times that water's own variation and never less than 0.02. Glint and slicks change the water from one part of a picture to the next, and the pictures of a pass differ in brightness |
| Pictures of the pass | one scene | three, overlapping. A place belongs to the first picture that covers it, so a boat is counted once |
| Judge | a vision model on the cluster's GPU, then five checks | four rules on size, place and colour, on this Mac. The vision model was asked afterwards, as a comparison (below) |
| At rest or under way | not told apart | a wake at least 30 m long and three times its width, or a spot that sits in a different place in bands taken a moment apart, is under way |

A vision model was needed at 10 m because a boat there is a pixel or two, and only what
surrounds it says what it is. At 3 m a boat has a size, a shape and a colour, and plain
rules were enough for a trial. They are in `judge()`, each with what it is for:

- **small**: under 3 pixels. Nothing was this small.
- **shore**: the middle of the spot is within 30 m of land.
- **ground**: the spot stands out no more in the visible bands than in near-infrared.
  Rock, sand, shell banks and plants are like that, and so is the plainest sun glint;
  white paint and white water stand out more in the visible.
- **glint**: dim, barely whiter than that, and with no small bright middle: sunlight
  off the rougher water along the edge of a slick.

The eight bands of a PlanetScope picture are taken a moment apart, so a moving boat is
strung out in colours along its track, green ahead of red and blue. The order was
measured from the boats with wakes in these pictures, not read from Planet. A boat on
a mooring moved under 2.5 m between the first band and the last; boats with wakes moved
3.5 to 42 m.

The Sentinel-2 count's checks for cloud and for rough sea had nothing to act on: the
day was cloudless and calm. Its check for fixed things needs many days. None of the
three has been tried at 3 m.

### What it found

223 candidates. 164 kept as boats: **117 at rest and 47 under way**. 59 dropped: 41 as
ground, 11 as glint and 7 at the shore. Three of the 59 were boats (below).

### The hand check

Every one of the 223 was judged by eye from its picture, 192 m across. This was done by
Claude, the AI assistant that built the trial, not by a person. With 223 candidates
there was no need to sample. "Certain" means a hull-sized bright spot like its
neighbours on a mooring, or a wake. "Likely" is a small dim spot that could be a dinghy
or a mooring buoy.

The rules were set in two steps, and the check is reported the same way:

1. The first rules were set on Urquharts Bay (72 candidates) and on the glinting water
   east of 174.59 (49). They were then tried on the rest of the box (102), whose
   candidates had not been looked at.
2. That test let through rocks at the foot of cliffs, drying sandbanks and shell banks,
   and waves breaking on a bar. The shore and ground rules were added to deal with
   them. So the last row below is not a test on fresh pictures: there are none left
   from this day. The next day ordered is the test.

| Kept as boats | Certain boat | Likely boat | Not a boat | Can't tell |
|---|---|---|---|---|
| First rules, on the part not used to set them: 99 | 50 | 25 | 22 | 2 |
| Final rules, whole box: 164 | 105 | 51 | 5 | 3 |

So 95% of what the final rules keep are boats by eye, and 64% certainly. Of the 5
that are not, 2 are white water at the river mouth in the south of the box, 1 is a
pale line on a bank inside the harbour, and 2 are glint.

Of the 59 dropped, 53 were not boats, 3 could not be told, and 3 were boats: two with
red or pink tops, and an orange vessel some 50 m long at rest in the bay, all dropped
by the ground rule. A boat that is not white is the rule's known cost.

What the rules never saw: in the main mooring field of Urquharts Bay 27 boats were
found, and about 5 fainter specks beside them were not (dinghies or buoys; they cannot
be told apart). Boats in the marina, at wharves and on the beach are not looked for.
Rivers and ponds count as water, and gave three of the dropped candidates.

At rest against under way, for the 156 kept boats that are boats by eye: the rules and
the eye agree on 151. Four with a short or curved wake were called at rest, and one dim
speck was called under way. By eye, over every candidate: **114 boats at rest (62
certain, 52 likely) and 45 under way.**

### Slicks, glint and the step between pictures

- **Slicks** are dark in near-infrared. They made no false boats by themselves. Their
  edges did: 29 of the 49 candidates east of 174.59 were glint off rougher water along
  slick edges, as dim streaks 45 to 600 m long. The ground and glint rules drop 27 of
  those and keep 2. Three more cannot be told from a small boat's wake.
- **Sun glint** on open water away from slicks made no candidates. The floor rises
  with the water's own variation, which was 0.002 to 0.005 across the box.
- **The step in brightness** between pictures made none either, because a spot is
  compared with the water around it and each picture is searched separately. None of
  the 223 candidates' pictures shows the join.
- **The shore** was the largest source of false boats, not the open water: 23 of the
  25 false boats the first rules kept were rocks, banks, a beach and breaking water.
  Wet sand is dark in near-infrared, so a drying bank reads as water with bright things
  on it. A charted coastline and drying line would do this better than a brightness
  rule.

### The vision model, as a comparison

The numbers above are from the rules alone. Afterwards, on 3 December 2026 and with the
owner's agreement, the 223 candidate pictures (not the ordered files) were copied to
private storage on the cluster and shown to the model the Sentinel-2 count uses,
Qwen3-VL-8B on the L4, by `scripts/planet_boats_ask.py`. It was asked whether the thing
in the middle is a boat, land, glint or something else, and of each boat whether it is
moving or still. It was asked twice over: with no examples, and after eight pictures
with their answers (four boats, two of land, two of glint), all taken from the two
parts of the box the rules were first set on. The job took 45 minutes, of which the
asking took two; the rest was starting the model.

Against the same by-eye labels:

| Judge | Asked | Kept as boats | Boats | Not boats | Can't tell | Boats it dropped |
|---|---|---|---|---|---|---|
| Model, no examples | 223 | 24 | 24 | 0 | 0 | 135 |
| Model, eight examples | 215 | 150 | 144 | 3 | 3 | 11 |
| Final rules, the same 215 | 215 | 160 | 152 | 5 | 3 | 3 |

And on the 102 candidates from the part of the box that gave neither the first rules
nor the examples:

| Judge | Kept as boats | Boats | Not boats | Can't tell | Boats it dropped |
|---|---|---|---|---|---|
| Model, eight examples | 73 | 70 | 2 | 1 | 5 |
| First rules | 99 | 75 | 22 | 2 | 0 |
| Final rules (set after seeing this part) | 77 | 73 | 3 | 1 | 2 |

- **With no examples the model is no use here.** It called 199 of the 223 glint,
  moored boats and boats with wakes among them.
- **With eight examples it does about as well as the rules.** The two agree on 195 of
  215. On the part neither had seen it kept 2 false boats where the first rules kept
  22: it knew rocks and banks from two pictures of land, where the rules needed two
  more checks.
- **It keeps boats that are not white.** Of the three boats the ground rule drops, it
  kept the pink one in Urquharts Bay and the orange vessel. The 11 boats it dropped are
  mostly small dim spots, and two boats with wakes.
- **It is worse at telling a boat at rest.** Of the 144 boats it kept, it called 17
  boats at rest moving. The rules are wrong on 5 of 152.

The by-eye labels were made by the same assistant that wrote the rules, so they may
lean the rules' way. A person's labels on a sample would settle that.

So the model is not needed to count this day, and is a sound second opinion: the rules
to find the spots and to tell rest from under way, the model to say what a spot is
where the colour rule is weakest. Asking is cheap once the model is up. Only pictures
of candidates go to the cluster, into `/project/breamfish/planet-trial/`, which only
the `breamfish` account can read. Nothing from it is published.

### Where the boats at rest were

By eye, 95 of the 114 boats at rest were inside the harbour (north of Busby Head) and
19 outside it.

- Inside, nearly all are on moorings. Chains of five or more boats at rest within
  150 m of each other: 22 in Urquharts Bay, 15 off Taurikura (174.525, -35.829), 9 in
  McLeod Bay (174.500, -35.815), 5 just north of it, and 5 in Marsden Bay off One Tree
  Point. Another 37 are in shorter strings or alone: 20 off One Tree Point and Marsden
  Bay, the rest along the north shore.
  The place names are from memory of the chart, not checked against it. One picture
  cannot tell a mooring from a visit: that takes the same boat in the same place on
  other days.
- Outside: 19 boats at rest and 26 under way. The 19 are two in Smugglers Bay, four off
  the coast from Ocean Beach to Bream Head, four off Busby Head and in the entrance, and
  nine on open water 2 to 7 km from land, one of them the orange vessel. These are the
  boats the layer is meant to show and mostly cannot: at anchor or drifting. They are
  where boats were, not where fish are; nothing in a picture says what a boat is doing.

### Against Sentinel-2

`compare` puts the 164 kept boats into the layer's 1 km squares (320 in the box).

| Where the boat is | At rest | Under way |
|---|---|---|
| In one of the 13 squares the layer leaves out as fixed | 77 | 9 |
| Where the layer has no square (close to shore, or rarely clear) | 14 | 0 |
| In a square the layer counts | 26 | 38 |

- **The fixed places.** 91 of the 117 boats at rest are where the layer shows nothing by
  design. Its fixed squares are right about the moorings: every mooring field above is in
  one, or closer to shore than its squares reach. But the fixed squares also held 9 boats
  under way, and 2 at rest in the entrance channel: some of what the layer calls fixed is
  a busy channel, not a mooring.
- **The squares it counts.** The layer's long-run figures say Sentinel-2 sees 9.4 boats
  in these squares on a weekend or holiday pass, and 5.8 on any pass. Its busiest
  passes in this box had 36 (27 October 2019), 28 (4 January 2021) and 26 (9 January
  2022). The 3 m pictures have 64 on one fine summer Sunday: 38 under way, about what
  Sentinel-2 finds on its best days, and 26 at rest on top of that.
- **The pattern.** 42 of the 44 counted squares with a boat in the 3 m pictures have
  had a boat in Sentinel-2 at some time, but most squares have. Boats under way fall in
  the layer's busy squares (15 of 38 in its top two bands); boats at rest are spread
  over its quiet ones (6 of 26). One day is too few to say more.
- **The nearest Sentinel-2 pass** was Thursday 8 January 2026 at 11:26, three days
  earlier and a weekday: 11 boats over its whole scene, 4 inside this box. There was no
  counted pass within a day or two, so there is no like-for-like comparison.
- At 3 m, 88 of the 114 boats kept as at rest lifted near-infrared by less than 0.06, the
  least the Sentinel-2 count accepts, before being averaged into a 10 m pixel. That is why
  it sees so few of them.

### The tide

The picture was taken at 22:52 UTC on 10 January. By LINZ's table for Marsden Point
and the site's own tide curve: 1.89 m, rising at 0.39 m an hour, 3.6 hours after low
water (0.9 m at 08:16) and 2.7 hours before high (2.5 m at 14:32), a range of 1.6 m.

How boats could be set against the tide once there are more days:

1. For each picture, `tide_stage()` gives the hours from the nearest high water
   (-6 to +6), the height, the rate and the range.
2. Put pictures into six stages of about two hours. For each anchoring area the owner
   supplies, the figure is boats at rest per picture that saw the area clear, stage by
   stage, always with the number of pictures behind it.
3. Read nothing from a stage with fewer than five pictures. Six stages make that 30
   pictures at the least.
4. Compare weekends with weekends. A stage that happens to hold the summer Sundays
   will look busy whatever the tide does.
5. At a fixed hour, the stage of the tide is tied to springs and neaps. Through 2026, days
   with high water near 22:50 UTC, the middle of the passes, have a mean range of 2.0 m,
   and days with low water near it 1.5 to 1.6 m. So "more boats at high water" and "more
   boats on spring tides" cannot be fully told apart from these pictures. Keep the range
   beside the stage.
6. The site's tidal currents ([currents.md](currents.md)) give the stream at each
   boat's own place and time, which may say more than the stage at Marsden Point.

The time of day cannot be studied: the passes are all between 10:20 and 12:30.

### Four more days and the islands

On 3 December 2026 the owner ordered the four days proposed after the first run, and
the Hen and Chickens on one of them. `scan` ran on each with the rules exactly as they
stood after 11 January, so these days are the test on pictures the rules had never
seen. Nothing was tuned afterwards.

| Order | Box | Estimate |
|---|---|---|
| Thu 6 November 2025, 11:55 | the boats box | 530 km² |
| Sun 7 December 2025, 11:54 | the boats box | 583 km² |
| Sat 7 February 2026, 12:18 | the boats box | 579 km² |
| Sun 14 June 2026, 11:00 | the boats box | 598 km² |
| Sun 14 June 2026, 10:59 | the Chickens with 1 km round them | 40 km² |
| Sun 14 June 2026, 10:59 | the Hen and Sail Rock with 1 km round them | 76 km² |

2,406 km² by the script's estimate. Planet's own figure for the quota used read
0 km² before and after every order, so how it charges is still not known.

**The islands.** The two island boxes were measured from the land cells of the 100 m
depth grid, with 1 km added: 174.6793 to 174.7952° east and 35.9058 to 35.8717° south
for the Chickens, 174.6851 to 174.7581° east and 36.0121 to 35.9425° south for the
Hen and Sail Rock. On 14 June another satellite photographed them 73 seconds before
the pass over the boats box. They matter: in the Sentinel-2 count, 391 of the 2,055
boats seen since 2017 were in the box round both groups.

**The hand check** was again by the assistant, not a person, and quicker than the
first: one look at a sheet of every candidate kept, and of the candidates dropped on
7 February and 14 June only. It was not done twice.

| Day | Tide at Marsden Point | Candidates | Kept | Boats by eye | Not boats | Can't tell |
|---|---|---|---|---|---|---|
| Thu 6 November 2025 | 1.49 m, falling, 3.3 h after high | 1,156 | 134 | 38 | 90 | 6 |
| Sun 7 December 2025 | 2.41 m, falling, 1.8 h after high | 289 | 62 | 47 | 8 | 7 |
| Sat 7 February 2026 | 2.70 m, at high water | 100 | 80 | 74 | 2 | 4 |
| Sun 14 June 2026 | 0.73 m, falling, 1.3 h before low | 198 | 135 | 125 | 10 | 0 |
| The islands, 14 June 2026 | the same | 81 | 14 | 14 | 0 | 0 |

**Where the rules held.** On 7 February and 14 June, 199 of the 215 kept were boats
(93%), against 95% on the day the rules were set on. All ten false boats on 14 June
were surf on the ocean beach: it was near low water with a swell running, the waves
broke more than 30 m out from the sand, and breaking waves move, so they show the
coloured fringe of a boat under way. No rule looks for surf. Of the 63 dropped on
14 June, three were boats (one with a wake, dropped as glint; one red; one dim) and
one was a ship of about 150 m at anchor. Of the 20 dropped on 7 February, two were
boats, neither of them white. (7 February was not as sound as it looked: the mended
count found 41 more boats there, on water the first mask had taken for land.) At the
islands every one of the 14 kept was a boat, and
the 20 dropped at the shore were rock and one cloud; the 47 dropped as ground there
were not looked at.

**Where they failed: sun glint, in two ways.**

- *6 November.* A band of wind-ruffled water down the east of the box shone in
  patches. It gave 937 of the 1,156 candidates. The rules dropped most as ground, but
  kept 90 as boats under way, because a patch of glint is long, and its bands do not
  line up. By eye none of the 90 is certainly a boat. West of the band, 38 of the 44
  kept were boats.
- *7 December.* The glint was so bright that the near infrared passed 0.06 over most of
  the bay, and the water mask took it for land. The count looked at 82 km² of water,
  where 11 January had 390 by the same measure (overlaps counted twice). So the
  47 boats are the harbour and a strip of the bay only, and the day cannot be counted.

Planet's "clear" figure says nothing of this: the two days were 94% and 96% clear.
Nor do the angles in a search result tell the four summer days apart. On all four the
sun was 63° to 68° up and the satellite looked within 6° of straight down, and two
had glint and two had little. What differed must be the wind, which Planet does not
record. On 14 June the sun was 28° up and the water was dark from edge to edge: a
low sun cannot reach a camera looking straight down unless the sea is very rough.

**Other things the new days showed.**

- *At rest against under way.* On 14 June, by eye, about 89 of the 125 boats were at
  rest and 36 under way; the rules had 14 of the 125 wrong, ten of them boats with
  a short wake called at rest. On dark winter water a boat's spot is fatter, so a
  short wake is not three times as long as it is wide. At the islands 5 of the 14 were
  called at rest and showed a wake; by eye 11 of the 14 were under way.
- *One boat was counted twice* on 14 June, at the edge of a picture. `scan` looks for
  spots a little closer to a picture's edge than it takes the picture to cover.
- *Ships are not counted.* Anything brighter than the land threshold over more than
  400 pixels is taken for land, which is a ship of about 100 m. A ship under way in
  the bay on 7 February was not a candidate at all.
- *Wakes sparkle in glint.* On 7 December the wake of a moving boat is a line of red,
  green and blue dots: each band caught a different glitter.

**Boats by eye, day by day**, in the boats box: 159 on Sunday 11 January, 125 on Sunday
14 June, 74 on Saturday 7 February, 38 on Thursday 6 November west of the glint, and
47 on Sunday 7 December in the part that was searched. The last two are not counts of
the box. A fine winter Sunday had four fifths of the boats of a summer holiday Sunday.
These are the first run's figures; the mended count's are in the next section.

**The tide** now has five points: near low (14 June), 3.3 hours after high
(6 November), 1.8 hours after high (7 December), 2.7 hours before high (11 January)
and high water (7 February). Nothing can be read from them. Three usable days, in
three seasons, are far short of the 30 that the plan above asks for.

### The count mended

On 3 December 2026, with the owner's agreement, the count was changed for what the
fresh days broke, and each change was tried on all five days and the islands. From
here on no day is a test on fresh pictures: the rules below were changed while looking
at these days. The next day ordered is the test, and it follows this section.

| Step | As first run | Mended |
|---|---|---|
| Water | each picture's own near-infrared, under 0.06 | a land file made from all five days |
| Glint | dim, barely whiter than ground, no small bright middle | the same without "dim": the patches of 6 November were bright |
| Rough water | no rule | dropped where 20 or more spots already dropped as ground or glint, each over 100 m from land, lie within 1 km |
| Surf | no rule | dropped within 75 m of land if 30 m long or more, or shifted 3 m or more between bands |
| Under way | a wake 30 m long and 3 times its width, or a shift of 2.5 m | 1.8 times its width, or a shift of 3 m |
| Counted once | by the first picture that covers the place | and a spot within 30 m of one found in another picture is the same boat |

```bash
uv run python scripts/planet_boats.py land data/planet/land.tif data/planet/raw/<order>/PSScene ...
uv run python scripts/planet_boats.py scan data/planet/raw/<order>/PSScene data/planet/boats/<day> --land data/planet/land.tif
uv run python scripts/planet_boats.py judge data/planet/boats/<day>
```

**The land file** is what mended the water mask. Glint is as bright as land in
near-infrared, but only on some days; land is bright on every day. So `land` reads
every day's pictures (one folder a day) and writes one file at 3 m:

- *land*: bright on every day that saw the place;
- *dries*: not that, but shown as land by a day without glint. These are banks and
  beaches the tide covers. `scan` takes them for land only where the picture in hand
  shows land too;
- *water*: the rest, however bright one day makes it.

A day is without glint if under 3% of what is not land looks like land on it. The
share was 1.3% on 11 January and 1.5% on 14 June (at low water, with the banks dry),
and 4.4%, 8.4% and 72% on 6 November, 7 February and 7 December. The file has
119.4 km² of land, 8.2 km² that dries and 313.5 km² of water. It is made from ordered
pictures, so it stays under `data/planet/` and is not in this repo. The islands were
scanned without one: only one day of them is held, and it had no glint.

Two other ways were tried first and dropped. Tests on colour (near-infrared against
green, and against red) all failed where the glint was strong. A land file without the drying class lost 21 boats over the banks on two days:
dry sand counted as water and made the water around it look bright.

**The result**, against the same by-eye labels, kept by place so that they follow a
boat from one run to the next. The 74 candidates the mended count kept that the first
had not were looked at afresh. Water is the sum over a day's pictures.

| Day | Water searched, km² | First run: kept | Boats, not boats, can't tell | Mended: kept | Boats, not boats, can't tell |
|---|---|---|---|---|---|
| Sun 11 January 2026 | 390, then 390 | 164 | 156, 5, 3 | 160 | 153, 4, 3 |
| Thu 6 November 2025 | 366, then 384 | 134 | 38, 90, 6 | 36 | 35, 1, 0 |
| Sun 7 December 2025 | 82, then 398 | 62 | 47, 8, 7 | 74 | 63, 5, 6 |
| Sat 7 February 2026 | 362, then 415 | 80 | 74, 2, 4 | 122 | 115, 2, 5 |
| Sun 14 June 2026 | 422, then 423 | 135 | 125, 10, 0 | 118 | 118, 0, 0 |
| The islands, 14 June 2026 | 104, then 104 | 14 | 14, 0, 0 | 14 | 14, 0, 0 |
| All | | 589 | 454, 115, 20 | 524 | 498, 12, 14 |

So 77% of what the first run kept were boats by eye, and 95% of what the mended count
keeps. It keeps 524: 360 at rest and 164 under way.

- *6 November.* The 90 patches of glint are gone, and so is every candidate east of
  174.59: 769 dropped as ground, 138 as glint, 25 as rough water. A boat in that band
  would have been dropped with them. On a day like this the band is not counted; it is
  not empty.
- *7 December.* The whole bay is now searched, and 20 boats were found in it that the
  first run could not see, one of them a ship of about 85 m. It is still the worst
  day: 11 of the 74 kept are not boats or cannot be told.
- *7 February.* 41 more boats, 33 of them at rest and most of those on the moorings
  off Taurikura. The first run had taken hazy shallow water there for land, and
  nothing in its figures showed it. This is the largest thing the land file found.
- *14 June.* The ten breaking waves are gone and no false boat is left. The 125 of
  the first run held one boat twice.
- *11 January*, the day the first rules were set on, barely moved.

**What it cost.** 21 boats that the first run kept are not kept now, against 66
gained:

- 6 dropped as glint (two each on 11 January and 7 December, one each on 6 November
  and 14 June). They are boats that are not very white and have a broad bright middle,
  which the "dim" test used to let through.
- 4 dropped as surf (three on 14 June, one on 11 January): boats close in to the shore
  that are long or moving. The rule cannot tell a boat making a wake 50 m off a beach
  from a wave breaking there, and it drops a large vessel lying at a wharf.
- 11 no longer found (seven on 6 November, two each on 7 December and 14 June): faint
  spots that only just passed the floor before. With the banks known as land, the
  water beside them is measured a little differently.

A first form of the rough-water rule (5 spots within 500 m) dropped nine more boats
on 7 December, in mooring fields where dark-hulled boats had been dropped as ground
and were then counted as glint. The wider form drops none of them. Its two figures
were set on two days, and are the least tested numbers here.

**At rest against under way.** The mended rules disagree with the eye on 12 of 497
boats, where the first run disagreed on 28 of 454: 3 of 118 on 14 June where it was
14 of 125, and 1 of 14 at the islands where it was 5. On 6 November, 7 December and
7 February the eye's call was taken from the rule's unless it looked wrong, so those
days lean the rules' way.

**What is not mended.**

- *Cloud.* There is no rule for it, and these days had almost none over the water.
  Planet's own mask is no help at this size: it calls two of 7 February's plain wakes
  cloud.
- *Boats that are not white* are still dropped as ground. So was a ship of about
  150 m at anchor on 14 June. With the land file a ship is no longer taken for land,
  but nothing here is meant to count ships.
- *The twelve false boats left*: four on 11 January and five on 7 December (glint,
  the edges of banks, white water), a wave breaking on a rock 78 m from land on
  6 November, and two on 7 February. Two of the twelve are white water on rocks off
  Ocean Beach. One was first written down as a piece of cloud and one as "can't
  tell"; the fresh day, below, showed what they are.
- *A new place has no land file* until several days of it are held, one of them
  without glint.
- *The labels* are still the assistant's, from one look, and the same assistant
  changed the rules while looking at them.

**Boats by eye, day by day**, in the boats box, as the mended count has them: 153 on
Sunday 11 January, 118 on Sunday 14 June, 115 on Saturday 7 February, 63 on Sunday
7 December, and 35 on Thursday 6 November west of the glint. The first four are now
counts of the whole box, 7 December a poor one. A fine winter Sunday had three
quarters of the boats of a summer holiday Sunday, and so did a summer Saturday.

### A fresh day: Sunday 5 July 2026

The test the last two sections ask for. On 3 December 2026 the owner agreed to one
more day: Sunday 5 July 2026 at 10:24, three pictures, 522 km² by the script's
estimate (Planet's quota figure still read 0 km² afterwards). It was chosen from the
list before anything of it was seen: a winter Sunday, 100% clear, the cheapest. The
count ran on it once, with the code as committed after the mend and the land file as
built then, and nothing has been changed since.

The tide at Marsden Point was 2.36 m, rising, 0.6 hours before high water. The count
searched 367 km² of water. There was no glint: the rough-water rule dropped nothing.

Every one of the 145 candidates was judged by eye, by the assistant, from its picture,
with the rule's answer in view.

| | Candidates | Boats | Not boats | Can't tell |
|---|---|---|---|---|
| Kept: 77 at rest, 8 under way | 85 | 79 | 5 | 1 |
| Dropped: 25 at the shore, 19 as ground, 14 as surf, 2 as glint | 60 | 3 | 54 | 3 |

- **93% of what was kept are boats by eye**, against 95% on the days the rules were
  changed on. So the mend holds on a day it had not seen, on dark winter water without
  glint. It says nothing yet about a fresh day with glint.
- **All five false boats are white water.** Three are rocks awash off Ocean Beach,
  170 to 350 m from land, with a swell breaking over them near high water. One is a
  wave breaking 83 m off the same beach, just past the surf rule's 75 m. One is a
  line of foam.
- **Three boats were dropped**: one under way, dropped as glint; one at rest 42 m off
  a beach, dropped as surf; one with a red-brown top, dropped as ground. These are
  the costs already named.
- **At rest against under way**: the rules and the eye agree on all 79, 74 at rest
  and 5 under way.
- 76 of the 79 boats were north of Busby Head, in the harbour, and 51 in mooring
  fields. A winter Sunday at 10:24 had three boats outside the harbour.

**The rocks are a new finding, and need more than one day to see.** The same three
places off Ocean Beach hold a candidate on every one of the six days. When the rocks
stand dry they are dropped as ground; when the sea breaks white over them they pass
for boats. That is the Sentinel-2 count's check for fixed things, which the trial
never had because it needs many days.

**Boats by eye on 5 July**: 82 in the box, 79 kept and 3 dropped.

### The check for fixed things

Added afterwards on 3 December 2026, with the owner's agreement. It is in `fixed()`:
a kept spot within 30 m of a spot that other days' counts dropped as ground, on two or
more of those days, is a rock and not a boat. `scan` and `judge` make the check when
given the other days' output folders:

```bash
uv run python scripts/planet_boats.py judge data/planet/boats/<day> --other-days data/planet/boats/<day> ...
```

A boat on a mooring is in one place day after day too, but it is white every day and
is never dropped as ground. Two days are asked for, not one, because one day's patch
of glint can lie where another day has a boat: with one day the check would have
dropped six boats.

Run over the six days of the boats box, it drops five false boats and no boat: the
three of 5 July, one of 7 December and one of 7 February. All five are the three
rocks off Ocean Beach, so that is all it has been shown to do. It was set while
looking at 5 July, which is therefore no longer a test of anything: the figures of
that day in the section above are the test, and the table below is not.

| Day | Kept | Boats by eye | Not boats | Can't tell |
|---|---|---|---|---|
| Sun 11 January 2026 | 160 | 153 | 4 | 3 |
| Thu 6 November 2025 | 36 | 35 | 1 | 0 |
| Sun 7 December 2025 | 73 | 63 | 4 | 6 |
| Sat 7 February 2026 | 121 | 115 | 1 | 5 |
| Sun 14 June 2026 | 118 | 118 | 0 | 0 |
| Sun 5 July 2026 | 82 | 79 | 2 | 1 |
| The islands, 14 June 2026 | 14 | 14 | 0 | 0 |
| All | 604 | 577 | 12 | 15 |

The islands have one day, so the check cannot be made there. A place needs three
days held before it can be made at all.

### What to do next

1. **Have a person check a sample.** Every by-eye figure here was made by the
   assistant that wrote the rules.
2. **Test the check for fixed things on the next day ordered.** It was the one change
   the fresh day asked for, and it has been shown on three rocks only. The wave
   breaking 83 m off the beach is still kept: the surf rule's 75 m is not far enough
   out when a swell runs at high water.
3. **Choose days that will not have glint**, even now. The mended count no longer
   takes glint for boats, but it cannot count boats inside it: on 6 November a third
   of the box's water was left out. Winter passes are the safe choice: both winter
   days held were dark from edge to edge. Of the 15 usable days listed, nine fall
   between 19 April and 19 August. Summer days with little wind at the hour of the
   pass, from a wind record, have not been tried.
4. **A rule for cloud**, before a day with more of it is counted.
5. **Then a smaller box on many days**, as before: a pattern of where boats anchor,
   or anything about the tide, needs some 30 days. Cut to the owner's anchoring areas
   and the islands, say 150 to 250 km², that is two to three months of quota, and more
   days become usable, because a small box is more often covered by one clear picture.
   Each new box needs its own land file, so its first few days should be ordered
   together.

The vision model has not been asked about the days after 11 January. On that day,
shown eight examples, it knew rock and glint about as well as the rules. It would be a
second opinion on the false boats left and on the boats now dropped as glint or surf.
That means copying the candidates' pictures of five more days to the cluster's private
storage, which needs the owner's word first. The cluster's results container is public
and must never hold the pictures.
