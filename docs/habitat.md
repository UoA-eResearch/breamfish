# The snapper habitat index

Stage 2 of the [roadmap](roadmap.md). The map colours the bay by how well each 100 m square suits snapper in each season, and the [methods page](../web/methods.html) on the site sets out what that rests on.

The season's map is a **habitat index**. It ranks places within the bay, does not know how many snapper there are, and knows nothing of the day. The **catch forecast** starts from it and lays the hour's tide and the day's water temperature over it: see [By the hour](#by-the-hour-the-catch-forecast). The forecast is on trial: it has not been tested against catches, and it is a ranking in five classes, not a figure for the chance of a catch. Wind is in neither yet.

## What it is built from

Three factors, each turning one thing known about a square into a suitability from 0 to 1:

| Factor | Reads | Changes with season | How sure |
|---|---|---|---|
| Depth | the `depth` grid | yes: one curve per season | moderate in spring and summer, low in autumn and winter |
| Bottom type | the `bottom` grid | no | low |
| Distance from reef | the `reef_distance` grid | no | low |

The curves, the scores and the evidence for each are in one file, [`src/breamfish/species/snapper.toml`](../src/breamfish/species/snapper.toml). Each curve there has two paragraphs: `basis`, what is published, and `judgement`, what was decided here because nothing is published. Each piece of evidence cites a reference, and each reference says how much of it was read: the full text, the abstract, or a description in another source. A test (`tests/test_habitat.py`) refuses a curve with no basis or a citation with no reference.

The roadmap called for YAML. The file is TOML because Python reads TOML from its standard library, and the server installs nothing beyond the runtime dependencies.

Snapper here means larger fish, of about 27 cm and over. That is the size most of the studies sort at (they give it as the minimum legal size at the time); the site gives the length and does not state a size limit. Small snapper live differently (harbours, seagrass, structure on soft bottom), and the studies of them are not the ones the scores lean on.

## How it is combined

The index is the weighted geometric mean of the factors, so one poor factor cannot be averaged away by two good ones, and each square can show what each factor contributed. The weights are equal: nothing published says how to rank the factors against each other here. Where the bottom type is not mapped (about an eighth of the water), that factor is left out for the square and the other two carry it.

Suitabilities are stored in 200 steps, and the index is worked out from the stored values, so the factor bars a tap shows are exactly the numbers the index was made from.

## Five classes, cut season by season

The site shows five classes, not a figure. The classes are cut within each season, a fifth of that season's rated water to each as nearly as can be. "Highest" is the best fifth of the bay for that time of year.

They are not cut across the year, and that is deliberate. A season's depth curve gives the shape of that season, not how one season compares with another. The winter curve is nearly flat because almost nothing is known about winter, and pooling the seasons made winter look like the best time everywhere.

Water with the same index always shares a class. Where a curve is flat, a third of the bay can have one index; that block goes to the class its middle falls in (`habitat.fifths`), so a large block of average water is classed as the middle and a class can be much larger or smaller than a fifth, or empty.

## By the hour: the catch forecast

Built 5 December 2026, on trial. The map's "Catch forecast" switch shows it for the hour chosen in the panel; "Season" shows the index above. It is the owner's decision that these things go into the fish index, and the rules are theirs:

- 3 December 2026: tidal movement goes in. Slack is where the modelled current is under a quarter of its usual peak at that place.
- 5 December 2026: water temperature goes in. "Snapper don't come into shallow water when the water is colder".
- 3 December 2026: wind against tide goes in too, "not only comfort". Built 5 December 2026 ([below](#wind-against-tide)).

**The name is the owner's too** (5 December 2026): "I would like wording to reflect catch forecast or catch probability. As difficult as this might be, I don't want this to only be a comfort estimation." It was first built as the "habitat and conditions index", worded as not a catch forecast; that wording is gone.

What the word claims, and what it does not. It is a forecast in the plain sense: for each hour ahead it says where in the bay snapper are more likely to be caught, from the habitat, the tide, the wind against it and the water temperature. It is shown as the season's five classes. It is not yet a **probability**: a probability is a figure for the chance of a catch, and to give one the classes have to be set against records of catches, dated and placed, to see how much better "highest" fishes than "low". There are no such records yet. Getting them is the work that would turn the forecast's classes into chances: the catch log and the dated fishing reports of [the roadmap](roadmap.md)'s stage 4. Until then the site says beside the forecast that it is on trial and untested.

Nothing that could be read measures snapper catch or feeding against the tide, and nothing gives a temperature at which larger snapper leave shallow water. What was read, and how much of each source, is in each factor's `basis` and evidence in [the species file](../src/breamfish/species/snapper.toml). Two studies bear on the temperature rule, one each way. In the Mahurangi Harbour the oldest snapper were fewer in winter and spring than in the warmer months, though most tagged fish stayed (Usmar 2010); temperature there moved so closely with the season that the study could not tell the two apart. Against the rule as far as it goes: 16,165 snapper caught from private boats in 2024, whose capture depth "did not vary much during the year" (Maggs and others 2026). Nothing read sets snapper catch against a wind blowing against the tide either: what there is on wind is mostly about whether boats go out, and the one study that put wind into a model of snapper catch rates found no effect of it. So all three factors rest on the owner's judgement, their confidence is low, and the species file says so in each `judgement`.

### The three hourly factors

They are in the species file with the others, marked `hourly = true`, each with a `basis` and a `judgement`.

| Factor | Reads | Value | Where it counts |
|---|---|---|---|
| Tidal movement (`tide`) | the hour's current at the square's nearest wet point of the tide model, as a share of that point's usual peak | 0.3 at no current, 0.5 at a quarter of the usual peak, 1 from half of it | in full where the usual peak is 0.2 m/s or more, not at all below 0.1 m/s, a straight line between; nowhere further than 300 m from a wet point of the model |
| Wind against tide (`wind_tide`) | the forecast wind at the model cell nearest that point, and the hour's net flow there | see [below](#wind-against-tide): 1 unless there is enough wind, against the tide, with the tide running; 0.5 at the lowest | where the tide factor counts, and by the same share |
| Water temperature (`temperature`) | the day's sea surface temperature from the forecast, one figure for the whole map | see below | wherever the season's depth curve scores a square higher than the winter curve does |

The quarter is the owner's rule and the half is the share at which the panel calls the tide running (`config.TIDE_RUN`). The 0.1 and 0.2 m/s are from the approved plan. The values 0.3 and 0.5, the straight line and the 300 m were chosen here and are marked so in the file.

The hour's current is the average over the moments `tiderun.py` uses, so the hour that holds the turn of the tide comes out slack here as it does in the panel.

### Wind against tide

That it counts is the owner's decision of 3 December 2026. Everything about how was chosen here, is marked so in the species file, and is on trial. The approved plan asked for "a factor that falls when the wind is at or over a threshold and opposes a running current", starting from the comfort rating's 12 knots.

Three things are looked up for a tide point and an hour, each from 0 to 1:

| | Reads | 0 | 1 | Where the figures come from |
|---|---|---|---|---|
| Enough wind | the forecast wind's speed | 10 kn or less | 12 kn or more | 12 kn is `config.MODIFIERS["ebb_wind_kn"]`, as the plan says. The 10 was chosen here, so that a tenth of a knot does not switch a class on and off |
| Against the tide | how far the wind is from dead against the water: 0° is a wind from exactly where the water is going | 90° or more (square across, or with it) | 60° or less, either side | Chosen here, and wide on purpose (below) |
| The tide running | the hour's net flow as a share of the point's usual peak | a quarter or less | a half or more | `config.TIDE_RUN`: the owner's quarter for slack, and the share the panel calls running |

```
wind against tide = 1 - (enough wind x against the tide x the tide running) x (1 - 0.5)
```

Multiplied, because the rule needs all three at once. With all three in full the factor is 0.5, which is what the tide factor gives a square at a quarter of its usual peak: an hour of wind against a running tide is taken to cost as much as an hour of nearly slack water. That is a guess; nothing was fitted. Its weight is 1, like the tide's, and it is multiplied by the same share of the tide's weight at a square (`counts_with = "tide"`), so where the tide is too weak to be rated the wind against it is nothing.

**Why the angle is wide.** The tide's direction is the site's own model's. On MacDonald Bank, the one place it could be set beside a measured current, its bearing was 26° from the measured one, some of which may be the meter's compass, and its turn of the tide was 3 to 30 minutes late ([currents.md](currents.md)). And the wind is one figure for a cell several kilometres across. A narrow angle would claim more than either knows.

**The net flow.** The tide factor uses the average of the hour's speeds. This one needs a direction, so it adds the same moments as arrows (`Tide.day` in `habitat_hours.py`): where the water went on the whole. In the hour that holds the turn of the tide that is almost nothing, so no wind is against it, though the turn itself may be up to half an hour out.

**The wind** is the public forecast's field, the 48 model cells that the wind on the map is drawn from (`wind.json`, [data-sources.md](data-sources.md)), never the cluster's 1 km wind: the site does not lean on the cluster. Each tide point takes the nearest cell. The 6,043 points the forecast uses fall in 12 of the cells, and one cell holds 2,507 of them, so the harbour entrance is rated on one or two figures, and some of those are for land. Only those 12 cells are looked at: a gale inland neither counts nor gets in the way.

**When there is no wind to go on.** An hour counts only if every one of those cells has a speed from 0 to 150 kn and a direction. A day with a wind for fewer than half its hours is left out whole: the factor is 1, the day's file and `habitat_hours.json` say `"state": "missing"`, and a tap says so. A day when no cell reaches 10 kn at any hour is `"light"`: 1 everywhere, without being worked out.

**What was read** (5 December 2026), by searching the full text for wind and reading the pages found. None of it is about catch with the wind against the tide, and the one study that sets catch against the wind found nothing:

- Bian and Hartill (2015), boats returning to ramps from Northland to the Bay of Plenty: fewer on windier days, with wind and tide as separate terms of the model and nothing setting one against the other.
- Hartill, Vaughan and Rush (2011), the west coast: wind direction and strength decide whether people go fishing.
- The 2022 plenary chapter: wind speed and tidal state were offered to models of snapper landed per hour; no effect is given where that was read.
- Maggs and others (2026): observers on charter boats wrote down the wind, and the report does not set the catch against it.

- Wortmann (2020), Queensland: daily catch rates of snapper from commercial line fishing, 1988 to 2018, were standardised for wind speed and direction, and those "did not influence catch rates" (p. 7). The wind was a day's average from coastal weather stations, and there is no tide in the model. The site answered the fetch with a bot check, which was not worked around; the owner fetched the file.

So the only published test of wind against snapper catch that was read found no effect of wind by itself. It is another stock on another coast, commercial boats on offshore reefs, and a day's mean wind, and it does not ask the question this factor is about: wind against a running tide, hour by hour, in a harbour entrance. It is in the species file as evidence, and it is a reason to hold the factor loosely until catches can test it. The owner was shown this on 5 December 2026 and decided to keep the factor as built.

**What it did on the first forecast it was run on** (fetched 5 December 2026; every one of the eight days had enough wind at some hour to count). Set against the same days with the tide alone:

- at the hour it did most, 8,491 of the 20,375 tidal squares were a class or more lower (3 pm on 6 December);
- over a day, between 1,211 and 57,377 of the 489,000 square-hours were a class or more lower: 0.2% to 12%;
- nothing was raised.

An example from it: at 3 pm on 5 December the forecast had 13 kn from the west-south-west over a flooding tide, and points in the entrance channel scored 0.5. Whether a westerly against the flood at the entrance is what the owner means by wind against tide is theirs to say. Nothing here has been tested against catches.

It leaves out the sea the wind raises: no waves and no swell are in it. Those are in the comfort rating.

### Temperature without counting the season twice

The season's depth curves already hold the seasonal move: the winter curve scores shallow water lower than the summer one. A temperature curve of its own laid on top would count that move twice, once by the calendar and once by the thermometer.

So the temperature factor adds no depth figure. It asks how cold the water is, from 0 (17.3 °C or warmer) to 1 (15.2 °C or colder), and moves a square's depth score that far from its own season's curve towards the winter curve:

```
depth score used = (1 - cold) x season's score + cold x winter's score     where winter's is the lower
```

The factor stored for a square is that mixed score over the season's own, and its weight is the depth factor's, so the hourly index comes out as the season's index would with the mixed depth score in it, to within one of the 200 stored steps. What follows from that:

- in winter the factor is always 1: the season's curve is the winter curve already;
- it never raises a square, and never lowers one below what the winter curve gives it;
- deep water, where the winter curve is the higher of the two, is left alone;
- a warm spell in winter does nothing. The factor only holds the shallows back when a season runs cold.

The two temperatures are borrowed, and marked so. 17.3 °C is the mean sea temperature at the peak of spawning in the Hauraki Gulf egg surveys of 1974 to 1976 (Crossland 1980), by when the fish are on the inshore grounds. 15.2 °C is the forecast figure's own mean for August 2026, its coldest month in the one year looked at. Neither is a measured threshold for snapper leaving shallow water: none was found.

### What it would have done over a year

Checked on 5 December 2026 by feeding past days' temperatures in by hand: the forecast's own figure for 1 December 2025 to 4 December 2026, each day rated in its own season with that day's real tide.

- **It would have acted in spring only.** The day's figure was under 17.3 °C on 64 days of spring (1 September to 4 November) and on 76 days of winter, when the factor does nothing. No day of summer or autumn was that cold: the coldest summer day was 18.8 °C and the coldest autumn day 17.6 °C.
- **The coldest spring day**, 2 September 2026 at 15.6 °C (cold counts 0.81): 23,365 squares were lowered, 12,639 of them by a class or more. Most of those are in 10 to 20 m (8,441 of the 10,701 squares at that depth). Water of 5 to 10 m fell furthest in the index (0.05 on average); water under 5 m fell least (0.02), because the spring curve already scores it low; nothing deeper than 40 m moved.
- **A mild spring day**, 20 October 2026 at 16.7 °C (0.29): 22,454 squares lowered a little, 4,583 by a class or more.
- **A warm day**, 14 February 2026 at 22.2 °C: nothing changed. The map was the summer's with the tide laid over it.
- **A winter day**, 21 August 2026 at 14.8 °C: nothing changed, as built.
- **The tide** on those days: at the slackest hour 7,700 to 12,900 of the 20,375 tidal squares were a class or more below the season's; at the fastest hour 190 to 2,700 were.

So in spring the rule mostly holds back 5 to 20 m, not the very shallowest water, because that is where the spring depth curve stands furthest above the winter one. Whether that is what the rule means is the owner's to say.

Fed a figure it has not had in summer (15.6 °C in December), the summer map loses its highest class along the whole inner bay: the summer curve gives 5 m its top score and the winter curve gives it 0.4.

### The two temperatures against a shore thermometer

One year of a forecast model's figure is a thin thing to place two temperatures by. So on 5 December 2026, with the owner's yes to the download, the Leigh Marine Laboratory's record was read: the sea temperature at 9 am in under 2 m of water on the open coast at Leigh, about 53 km south-east of the harbour entrance, every day from 1 January 1967 to 29 January 2024 (Shears, Evans and Atkins 2023; 20,848 days, 496 of them filled in by the authors). It is about the water, not about snapper, and it is not this bay. What it shows:

| | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Mean, 1967 to 2023, °C | 19.9 | 20.7 | 20.5 | 19.4 | 17.6 | 15.8 | 14.5 | 14.1 | 14.4 | 15.3 | 16.7 | 18.3 |
| Mean, 2014 to 2023, °C | 20.4 | 21.3 | 21.1 | 20.0 | 18.3 | 16.3 | 15.1 | 14.5 | 14.6 | 15.5 | 16.9 | 18.7 |

- **17.3 °C comes late in spring at the shore.** The week's mean first reached it on 26 November in the middle year (31 October to 23 December across the years), and first fell under it on 28 May (9 April to 16 June). The water was under 17.3 °C on nine spring days in ten (every day of September, 99% of October, 71% of November), on 36% of the days of May and 19% of those of December. In the last ten years: 86% of spring days, 10% of May, 10% of December.
- **15.2 °C is not the bottom of a shore winter.** A usual August at Leigh is 14.1 °C (13.2 to 15.4 across the years), and August's mean was at or under 15.2 °C in 56 of 57 years. The water was at or under 15.2 °C on half the days of spring and on seven winter days in ten.
- **Crossland's 17.3 °C fits the record.** In the two seasons of the egg surveys the week's mean at Leigh reached 17.3 °C on 20 November 1974 and 19 November 1975.
- **Autumn is mostly clear of it, but not always.** A year had 8 autumn days under 17.3 °C in the middle case, none in 8 years of 58, and 20 or more in 15.

What follows. The forecast's figure was under 17.3 °C on seven spring days in ten in 2026 and was last under it on 4 November; the shore thermometer reaches it about three weeks later in a usual year. The two are different things (a model's open-bay surface against a thermometer at the shore at 9 am, and different years), so that is not a measured difference between them. But it says what the choice of temperature does: fed a shore or harbour temperature in place of the forecast's, the factor would hold the shallows back at full strength for half of spring and at some strength until late November, every year, and now and then in May and December. With the forecast's figure it stops in early November. Nothing was changed on the strength of this. Whether the two temperatures should move if a measured temperature is taken up is the owner's to decide, and it is one more reason to settle the source first ([data-sources.md](data-sources.md)).

### What the temperature is

`sst_c`: the sea surface temperature of Open-Meteo's marine forecast, the same figure the panel shows. It is a model's figure for the surface of the open bay, in cells about 8 km across that sit 7 km or more east of Marsden Point. It is not the shallows, not the harbour and not the bottom, which is where the fish are. A day's figure is the mean over the local day of the hours' means across the three zones, to 0.1 °C: one figure for the whole map, because all three cells are open bay and over a year their monthly means were within 1 °C of each other.

If the forecast holds the figure for fewer than half the day's hours, or the figure is outside 8 to 28 °C (`config.HABITAT_HOURS`; over a year it ran from 14.6 to 22.7), the factor is left at 1, the day's file says which, and a tap says so. What would do better is set out in [data-sources.md](data-sources.md).

### How the hour is combined with the season

```
hourly index = season's index x (each hourly factor ^ (its weight / the weight of the season's factors at the square))
```

That is the season's weighted geometric mean with the hourly factors' logarithms added to its sum, and the divisor left as the season's. With every hourly factor at 1 it is the season's index exactly. It is shown in the season's own five classes, cut once per season with the hourly factors at 1, so an hour can only move a square down from its season's class.

The divisor is the season's weights alone on purpose. Divided by all the weights, a factor sitting at 1 would pull every square towards 1, most where the season's index is lowest, and the map would brighten at every running tide.

Like the season's, the hourly index is worked out from stored values (200 steps), so the bars a tap shows are the numbers it was made from.

### What could not be read

Read for the temperature factor on 5 December 2026: the 2024 and 2022 plenary chapters on snapper, Paul 1976 and 1977, Crossland 1980, Maggs and others 2026 and Usmar's 2010 thesis by searching the full text and reading the pages found; the Leigh temperature record, worked through as a file; parts of three papers from elsewhere for context. The tide was read for on 3 and 5 December 2026: on the second day the thesis, Campbell and Taylor 2025 and Parsons and others 2018, none of which relates feeding or catch to the tide. The thesis asks that its author's permission be had before material from it is published, so the species file summarises it and quotes nothing.

These were wanted and could not be read. Nothing from them is in the species file:

- Paul (1968), Some seasonal water temperature patterns in the Hauraki Gulf, New Zealand Journal of Marine and Freshwater Research 2: 535-558. The temperature record behind Paul 1976. The publisher refused the request.
- A 2024 paper in the same journal, doi 10.1080/00288330.2024.2366022, on juvenile snapper leaving a reef. Refused likewise. Known only from a search engine's summary, which is not reading.
- Parsons and others (2014), the review already cited for other things, was not re-read for temperature: refused likewise.
- Cook, Herbert and Jerrett (2021), Marine Ecology Progress Series 659: 199-217, on seasonal growth. The publisher's site asked for a wait.
- Shears and Bowen (2017), Scientific Reports 7: 14527: the publisher sent the request to a sign-in page. The Leigh temperature record behind it was read, once the owner said yes to the download (above).
- Egli and Babcock (2004) beyond its abstract; Francis (1993, 1994); Scott and Pankhurst (1992).
- Hartill and others (2003) beyond its abstract: the publisher's page answers with a bot check, which was not worked around. It is the one paper on snapper and the tide in an estuary.
- Two theses in the University of Auckland's ResearchSpace: Garg, "Environment-recruitment relationships and catch data based analysis of movement patterns in New Zealand snapper" (2292/52985), and Drummond (2020), "How does diet affect snapper movement?" (2292/53643). The owner said yes to the downloads, but both are restricted: their full text is for signed-in members of the University only. That was not worked round.
- A thesis at Victoria University of Wellington on seasonality in west coast snapper. Refused.

The ones that could change the temperature factor most are Paul 1968, the 2024 reef paper and Garg's thesis, which is the only one found that analyses snapper movement from catch data. A member of the University can read all three, and Hartill 2003.

### What is built by hand and what the server makes

`scripts/build_habitat.py` ties each 100 m square to its nearest wet point of the tide model's constants and writes what the server needs to work without numpy:

| File | What |
|---|---|
| `web/public/habitat/snapper_tide_point.bin.gz` | For each square, which of the day file's tide points it reads (0: the tide does not count there) |
| `web/public/habitat/snapper_tide_weight.bin.gz` | How much the tide counts at each square, 0 to 1 |
| `src/breamfish/species/snapper_hourly.json` and `.bin.gz` | One row for each square an hourly factor can reach: the season's index, the depth scores, the tide point and its weight. 200 kB |

Both are tied to the version of the tide constants they were made from. **After the tide model's constants change (`scripts/build_currents.py`), run `scripts/build_habitat.py` and commit both.** Until then `tests/test_habitat_build.py` fails, and on the server the hourly index is refused and the season's map shows.

On the server, `src/breamfish/habitat_hours.py` (standard library only) runs inside `breamfish refresh`, after the currents:

- one file for each local day of the forecast, `habitat_snapper_<date>_<version>.json`, holding the hours, the hourly index at the squares the tide reaches, the day's index at the squares only cold water reaches, and each factor's values;
- `habitat_hours.json`, written last, naming the days, the season each falls in, and the water temperature and the wind each was rated on.

A day file is 846 kB (345 kB through gzip) when the water is not cold and no wind counts, 944 kB when the water is cold, and 1,040 kB (344 to 385 kB through gzip) on a day when the wind counts, and there are eight, so 6.8 to 8.3 MB in all, about what the currents' files beside them come to. The browser fetches one day at a time, and only when the switch is on "Catch forecast". A day's tide is predictable, so it is made once. It is made again when its water temperature moves by enough to change how cold it counts, or when its wind goes light or is lost, and then from the tide values already in the file. A day whose wind counts is worked out afresh whenever the forecast wind at the 12 cells changes, because the tide's direction is not kept: about 1.6 seconds a day. So the first run takes about 13 seconds, a refresh with nothing changed adds about 0.4 of a second, and a refresh after the wind forecast has moved for the whole week takes about 13 seconds again.

The browser does no arithmetic. It lays the hour's stored values over the season's grid and paints them with the season's class boundaries. If `habitat_hours.json` or a day's file is missing, old, or made for another version of the committed grids, the map shows the season's index and says so.

The day file names its factors and how each is laid out (by tide point, or one set of values for the day), and the tap panel draws a bar for each factor the manifest lists. Wind against tide was added as one more factor by tide point without changing either.

## Where it is not shown, and reach

- Water inside the no-take marine reserve is not rated. The mask is the reserve polygon in `web/public/layers/reserves.geojson`, by cell centre.
- For kayak fishing, water more than 3 km from the mainland shore is greyed out. For shore fishing everything beyond 150 m is greyed out, and the shore is drawn as a line of points, each rated by the mean index of the water within reach of it. The distances are in `config.REACH_M`. They are round figures chosen here, not rules or safety limits.
- Islands do not count as shore. Mainland is every piece of land that runs off the edge of the grid (`scripts/seabed/distance.py`).

The roadmap asked for reach along *accessible* shoreline. Whether a stretch of shore can be reached on foot is not checked yet; the site says so.

## How it tests against real records

The index is not built from records of snapper, so the few public ones can test it. [`src/breamfish/species/snapper_records.csv`](../src/breamfish/species/snapper_records.csv) holds one row per place and time: tagging stations and research trawl tows from OBIS, and iNaturalist sightings under open licences. `scripts/fetch_habitat_points.py` writes it.

Each record is compared with the index of its own season. The measure is AUC: the chance that the index at a recorded place is higher than at a place picked at random from the bay's rated water. 0.5 is chance. The numbers for the committed build are in [habitat-report.md](habitat-report.md) and on the methods page.

Read them knowing that:

- these are places someone caught or saw snapper, not a survey of presence and absence, and trawls cannot fish reef;
- the largest group, tagging in November and December 1993, gives positions to the nearest minute of arc, about 1.5 by 1.9 km. So every place is taken as the mean of the index within 1 km of it (`config.RECORD_WINDOW_M`), and so is everything it is compared with. That tests the broad pattern and nothing finer;
- places snapper are caught are not the same as places snapper are.

Two tests are not done yet. The research trawl records also say where tows caught *no* snapper, which would allow a proper presence-and-absence test. And the 2023 fish atlas (Stephenson et al., Zenodo 7083642) models snapper on a 1 km grid; comparing the two would show where they disagree. The atlas is a 1.8 GB download and has not been fetched.

## Rebuilding

```bash
uv run python scripts/build_habitat.py
```

Standard library only, no network, a few seconds. It reads `web/public/seabed/`, the species file, the reserve, the records table and the tide model's constants, and writes:

| File | What |
|---|---|
| `web/public/habitat/manifest.json` | Everything the site prints: curves, evidence, references, class boundaries, reach, the test against records |
| `web/public/habitat/snapper_index_<season>.bin.gz` | The index, one grid per season |
| `web/public/habitat/snapper_<factor>[_<season>].bin.gz` | Each factor's suitability |
| `web/public/habitat/reach.bin.gz` | Which fishing styles reach each cell (bits 1 boat, 2 kayak, 4 shore) |
| `web/public/habitat/snapper_tide_point.bin.gz`, `snapper_tide_weight.bin.gz` | Where the tide counts, for the hourly index |
| `src/breamfish/species/snapper_hourly.json`, `snapper_hourly.bin.gz` | What the server needs to make the hourly index |
| `web/public/habitat/shore.geojson` | The mainland shore as points, with a class for each season |
| `docs/habitat-report.md` | The numbers of this build |

Run it after `scripts/build_seabed.py`, after `scripts/build_currents.py` (the hourly index reads the tide model's constants), or after changing the species file, the reserve or the records, and commit the output with the change. `tests/test_habitat_build.py` rebuilds from what is committed and fails if the committed files are out of date.

To refresh the records (rarely needed; the sources hardly change):

```bash
python3 scripts/fetch_habitat_points.py
```

It keeps the raw answers under `data/habitat/raw/` (not committed) and needs the network only for what is missing there.

## Where the code is

- `src/breamfish/habitat.py`: the formula. Curves, the geometric mean, the classes, AUC, and the hourly index (`hourly_index`, `held_back`, `wind_against`). The only place an index is worked out. Standard library only, so the server can run it.
- `src/breamfish/habitat_hours.py`: the hourly index on the server. It reads the rows the build left, predicts the tide at their points, sets the forecast wind against it, and publishes a file a day.
- `src/breamfish/grids.py`, `src/breamfish/nztm.py`: reading the byte grids and projecting points, again without numpy.
- `scripts/build_habitat.py`: the hand-run build.
- `web/src/habitat.ts`: reads and paints the grids, and lays an hour's values over the season's. It works out nothing: a class is read from the stored index and the stored boundaries.
- `web/src/methods.ts`, `web/methods.html`: the methods page, laid out from the manifest.

## Limits

- It ranks places within the bay and says nothing of how many snapper are in it. In the November 2020 trawl survey the stratum from Bream Bay to Cape Rodney held fewer snapper for its area than any other part of the survey.
- No study has measured snapper by depth in autumn or winter in this stock since 1966, or in Bream Bay in any season.
- Seasonal movement differs on reef and on open ground (trawl catches on soft ground peak in spring, counts at reef edges in autumn). One depth curve per season cannot show both.
- No study compares adult snapper across bottom types by one method at one depth, and none counts them at increasing distance from reef.
- The squares are 100 m, and bottom type away from charted rock is a 2010 habitat map drawn at a coarse scale. A reef that the chart and that map miss is missing here.
- Two studies found that small structure on soft bottom matters more to snapper than whether it is sand or mud. No map of this bay shows that structure.

Of the catch forecast, as well:

- It ranks squares and hours. It does not say how much likelier a catch is in one class than in the next: nothing has been fitted to catches.
- All three of its factors are rules of thumb from fishing here. No study that could be read measures any of them. Of the two that bear on the temperature rule, one leans its way by season and one cuts against it. No record of catches has tested them.
- It can only lower a square. An hour with the tide running and the water warm shows the season's map unchanged.
- The tide counts at 20,375 of the 100 m squares, in full at 6,218: the harbour, its entrance and round the heads. Most of the open bay has too little tide to count, and 11,632 rated squares are further than 300 m from any wet point of the tide model.
- The water temperature is one forecast figure for the surface of the open bay. It does not know that the harbour's shallows cool faster and further than the bay.
- As it stands the temperature factor acts in spring only: in the year looked at no summer or autumn day was cold enough, and in winter it does nothing.
- The classes stay the season's fifths, so at slack water less than a fifth of the map is in the highest class.
- The points along the shore, shown for shore fishing, stay the season's.
