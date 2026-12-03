# Tidal currents

A map layer, on trial since 29 November 2026: the current the tide makes at the hour chosen in the panel, drawn moving like the wind. It is predicted from our own tide model of Whangarei Harbour and Bream Bay. It is the tide alone, averaged from surface to bottom, and it is not for navigation.

Nobody publishes tidal currents for the entrance as data. Reports for port consents describe models of it, and their figures are used below only to compare with.

## How it is made

The model was run once. What it left is small, is committed, and is all the server needs: nothing is fetched and nothing on the cluster has to be running.

1. **Depths** (`scripts/currents/bathymetry.py`). The site's own seabed merge ([seabed.md](seabed.md)), from the same cached sources, run on a wider frame. The site's grids stop at 174.37° E; the tide that fills the upper harbour goes through the entrance, so the model needs all of it. Water is everything below mean high water springs. Depths are turned to mean sea level (chart datum plus 1.63 m).
2. **Mesh** (`mesh.py`, with gmsh). Triangles 45 m across within about 4 km of the entrance, 70 m in the harbour, 160 m along open coast, growing to about 1.5 km offshore. About 53,000 points. Openings narrower than 60 m are closed and islands under 3 hectares are covered over.
3. **Boundary tide** (`eot20.py`). The open edge runs along 6,044,000 N, 1,762,940 E and 6,001,060 N (NZTM), 25 to 30 km from the entrance. Its level is the sum of ten waves from EOT20: M2, S2, N2, K2, 2N2, K1, O1, P1, Q1 and M4.
4. **Run** (`setup.py`, on the cluster). SCHISM 5.13, depth-averaged, 60 s steps, no density, wind or rivers, wetting and drying, one Manning friction of 0.025 everywhere, 188 days. Nodal factors are left at 1, so that what comes out is each place's own constants and the prediction applies the moon's 18.6 year cycle for its own date.
5. **Constants** (`harmonics.py`, on the cluster). Hourly levels and currents after the first three days, less the last 15 days, fitted at every mesh point by least squares with sixteen waves: the nine above without M4, and M4, MN4, MS4, 2MN6, M6, 2MS6 and M8. The usual rule asks for 183 days to tell K2 from S2 and P1 from K1; 170 is a little short of it, but the fit is well conditioned (1.5) without noise, so nothing had to be assumed about them.
6. **The site's file** (`scripts/build_currents.py`). The constants read onto a lattice: 110 m in the lower harbour and entrance, wider elsewhere. Places that dry at any hour of the run are left out, because a current with no water is not a current. Directions are turned from grid north to true north. Waves that nowhere reach 1 cm/s are dropped. Each point's usual peak is stored beside its constants, and the file names a few places ("The run of the tide in the forecast", below).
7. **Prediction** (`src/breamfish/currents.py`, `harmonic.py`, hourly on the server). The standard library alone. Each local day is one file, written once; `currents.json` says which there are. The browser adds nothing up: it draws what is in the file.

Friction, the depths and the boundary were set before the comparisons below and not changed after them.

## How it compares

The run of 29 November 2026 (188 days in 2 h 21 min on one 32-core node). The site prints the same figures, from `tide_currents.json`.

**Level at Marsden Point**, against waves fitted to the 1984 and 1985 gauge record. Over a year the two differ by 1.5 cm (root mean square), over the sixteen waves.

| Wave | Model | Gauge |
|---|---|---|
| M2 | 0.884 m, 220.9° | 0.894 m, 221.1° |
| N2 | 0.179 m, 194.4° | 0.177 m, 197.4° |
| S2 | 0.132 m, 276.8° | 0.139 m, 278.6° |
| K1 | 0.070 m, 1.5° | 0.073 m, 358.7° |
| O1 | 0.021 m, 326.8° | 0.020 m, 328.2° |
| M4 | 0.010 m, 109.5° | 0.013 m, 147.3° |

One degree of M2 is two minutes. M4, the wave shallow water makes, is the worst: the right size to 3 mm, and about 40 minutes early. It is the wave that decides whether the flood or the ebb is the stronger, so that is where a level check says least about currents.

**The last 15 days of the run, held out of the fit.** The constants rebuild the model's own current to 0.03 to 0.05 m/s at the entrance (root mean square) and its level to 0.9 cm. The worst places are shallow edges near Northport and in the upper harbour, up to 0.13 m/s. This tests the fit, not the model.

**Speeds, averaged from surface to bottom.** "Ordinary" is the median, over a year, of the fastest in each 12.4 hours. Springs and neaps are the 95th and 5th percentile of the ebb's.

| Place | Fastest in 2026 | Ordinary flood | Ordinary ebb | Springs ebb | Neaps ebb |
|---|---|---|---|---|---|
| Off Home Point | 1.34 m/s | 0.61 | 1.03 | 1.29 | 0.71 |
| Channel off Marsden Point | 1.22 m/s | 0.37 | 0.96 | 1.17 | 0.70 |
| Off Northport | 1.01 m/s | 0.54 | 0.74 | 0.95 | 0.50 |
| Middle of Bream Bay | 0.07 m/s | 0.05 | 0.05 | 0.06 | 0.03 |

What has been published ([data-sources.md](data-sources.md)) is 1.1 to 1.3 m/s at springs at Marsden Point, up to 1.5 off Home Point, neaps about half of springs near the port, and an ebb stronger than the flood. The model agrees on Marsden Point and on the ebb, is at or under the top figure off Home Point, and its neaps are more than half of its springs (0.50 to 0.71 against 0.95 to 1.29). Those figures come from other models and one study of the 1980s, at places only roughly the same, so this is a comparison and not a test. The ebb is not stronger everywhere: some places along the edge of the channel, such as about 1 km in from Home Point, have the stronger flood.

**Friction.** Two other values were run for four days, for information; neither was kept. 0.020 made the entrance 5 to 7% faster and the level at the gauge a little worse (2.8 cm against 2.3 over those days); 0.030 made it 3 to 8% slower with no change at the gauge. So the gauge cannot choose between 0.025 and 0.030, and the speeds are no better known than that. The head of the harbour is more sensitive (the range near Portland moves between 2.67 and 2.82 m) and has no gauge here to check it.

**Waves the fit does not have yet.** Since 3 December 2026 `harmonic.py` knows six more waves that shallow water makes: MSf, 2MS2, 2MN2, MO3, MK3 and S4. They are for the next run, which is a year long; the committed constants were fitted without them. 2MS2 is the closest of them to a wave already fitted (2N2), and the usual rule asks for 205 days to tell the two apart. Fitted to the Marsden Point gauge record with the other sixteen, the gauge has 2.4 cm at 2MS2's speed, 2.2 cm at 2MN2's and 1.7 cm at MSf's; the other three are under 4 mm. The sun and moon make waves of their own at the first two speeds (mu2 and L2), and the model's boundary does not carry those.

A trial fit of the 188-day run with all 22 (170 days, so short of the 205) shows both things. On the 15 days held out, the level at the gauge is rebuilt to 0.5 cm where the sixteen gave 0.9 cm, and off Northport to 0.4 cm from 1.0 cm; the current off Home Point is no better, at 0.04 m/s. And the model has 0.5 cm at 2MS2's speed and 0.6 cm at 2MN2's, a quarter of the gauge's. Counted over the 22 waves the model's level differs from the gauge's by 3.0 cm (root mean square), not 1.5 cm: about 2 cm each of mu2 and L2 is missing at the boundary. The committed constants are still the sixteen-wave ones.

## The run of the tide in the forecast

Since 3 December 2026 the panel gives the tidal current at one named place for each area of the forecast, hour by hour, and the best hours named beside each day leave slack water out. On trial, like the layer. `src/breamfish/tiderun.py` makes it; the limits are `config.TIDE_RUN`.

**Usual peak.** For every point of the lattice: the median, over a year of quarter hours, of the fastest current in each tide of 12.4 hours, flood or ebb. It is worked out from the constants as stored, with the moon's 18.6 year cycle left at its middle, so it belongs to no one year. That is why Home Point's is 1.06 m/s here and 1.03 in the table above, which is for 2026 and for the model's own nearest point.

**An hour** is the average of the current at four moments, a quarter of an hour apart, from half an hour before to half an hour after. So an hour that holds the turn of the tide comes out slow, though slack water is short. Its speed is the average of the speeds. Its direction is where the water went on the whole.

**Share and class.** The hour's speed over the place's usual peak is its share. Under 0.25 the hour is slack: the site owner's rule, from fishing here ("under about a quarter of the place's usual peak"). From 0.5 it is running; between the two it is moving. The 0.5 was chosen here. Flood or ebb is which way the water went along the flood's bearing, and the flood's bearing is the way the water goes, on the whole, while the level at Marsden Point rises.

**Not rated.** A place whose usual peak is under 0.2 knots (about 0.1 m/s) is not rated, because there wind and ocean currents are often the larger part ("What it leaves out"). Chosen here. 6,326 of the lattice's 13,446 points pass it: the harbour, the entrance and a little way out. The open bay does not.

| Place | Stands for | Usual peak | The flood runs to | Rated |
|---|---|---|---|---|
| Off Home Point, in the channel | Harbour entrance and Urquharts Bay | 1.06 m/s (2.1 kn) | 350° | yes |
| The channel off Marsden Point | | 0.99 m/s (1.9 kn) | 294° | yes |
| Off Northport | | 0.81 m/s (1.6 kn) | 297° | yes |
| The middle of Bream Bay | Inner bay | 0.05 m/s (0.1 kn) | 233° | no |
| The outer bay, north of the Hen | Outer bay | 0.08 m/s (0.15 kn) | 231° | no |

So of the three areas only the entrance has its tide rated. For the other two the panel says the tide is weak there, and their best hours go by comfort alone.

**The best hours of a day** (`conditions.best_window`) are the longest run of daylight hours still to come that are rated good for comfort with the tide not slack; failing that, fair. Only if the tide is slack through every such hour is comfort taken alone, and the panel says so. This moved from the browser to the pipeline: the browser only words it.

**Wind against tide.** The comfort rating lowers an hour at the entrance when wind or waves meet a strong ebb. The ebb used to be judged from the level alone (falling 0.25 m an hour or faster). Now a modelled ebb at half its usual peak or more counts too. Either is enough, so the model can add the warning but cannot take it away. In the week of 3 December 2026 the level marked 60 hours as a strong ebb and the model 61, 51 of them the same.

**What was looked at.** On a spring day (27 December 2026) and a neap day (19 December) the hours the panel calls slack off Home Point are the hours that hold the turns of the modelled current, every one. In the week of 3 December 44 of 192 hours there are slack, 65 moving and 83 running.

**What is not known.**

- In the model the current off Home Point turns about half an hour after high water at Marsden Point and 40 to 80 minutes after low water. No measurement here says whether that is right, and the wave that sets it (M4) is the one the model times worst.
- That slack water fishes worse is what people who fish here say. Nothing on this site has tested it against catches.
- One place stands for a whole area. A bank a few hundred metres from the channel turns at a different time.

## What it leaves out

- Wind, waves, rain in the rivers and ocean currents. In the open bay, where the tide runs at under 0.1 m/s, those are often the larger part.
- The difference between the surface and the bottom.
- Anything smaller than the mesh: eddies behind rocks, wharves and moorings. Structures on piles are not in it.
- Places that dry.
- Changes to the seabed since it was surveyed (1999 to 2025; the entrance is dredged).

## Making it again

```bash
uv run --group dev python scripts/currents/bathymetry.py           # needs data/seabed/raw/
uv run --with gmsh --with shapely python scripts/currents/mesh.py
uv run --with netCDF4 python scripts/currents/eot20.py ocean_tides.zip
uv run python scripts/currents/setup.py 30 188 0.025               # tasks, days, friction
```

Copy `data/currents/run/` to the cluster and run it ("The tide model" in the cluster repository's runbook), then `harmonics.py` there, then:

```bash
uv run python scripts/currents/check.py data/currents/constants.npz data/currents/about.json
uv run python scripts/build_currents.py data/currents/constants.npz data/currents/about.json
```
