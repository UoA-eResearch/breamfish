# Tidal currents

A map layer, on trial since 29 November 2026: the current the tide makes at the hour chosen in the panel, drawn moving like the wind. It is predicted from our own tide model of Whangarei Harbour and Bream Bay. It is the tide alone, averaged from surface to bottom, and it is not for navigation.

Nobody publishes tidal currents for the entrance as data. Reports for port consents describe models of it, and their figures are used below only to compare with.

## How it is made

The model is run by hand on the cluster, a year at a time. What a run leaves is small, is committed, and is all the server needs: nothing is fetched and nothing on the cluster has to be running. The committed constants are from the year run on 4 December 2026.

1. **Depths** (`scripts/currents/bathymetry.py`). The site's own seabed merge ([seabed.md](seabed.md)), from the same cached sources, run on a wider frame. The site's grids stop at 174.37° E; the tide that fills the upper harbour goes through the entrance, so the model needs all of it. Water is everything below mean high water springs. Depths are turned to mean sea level (chart datum plus 1.63 m).
2. **Mesh** (`mesh.py`, with gmsh). Triangles 45 m across within about 4 km of the entrance, 70 m in the harbour, 160 m along open coast, growing to about 1.5 km offshore. About 53,000 points. Openings narrower than 60 m are closed and islands under 3 hectares are covered over.
3. **Boundary tide** (`eot20.py`). The open edge runs along 6,044,000 N, 1,762,940 E and 6,001,060 N (NZTM), 25 to 30 km from the entrance. Its level is the sum of fourteen waves. Eleven are from EOT20: M2, S2, N2, K2, 2N2, K1, O1, P1, Q1, M4 and T2. Three are waves EOT20 does not carry, MU2, NU2 and L2, made from its larger ones (`infer.py`). Until 5 December 2026 the constants came from runs with the first ten alone; how the other four came to be taken up is in "Waves missing at the boundary", below. Given `ten` as its last argument, `setup.py` writes that first boundary again.
4. **Run** (`setup.py`, on the cluster). SCHISM 5.13, depth-averaged, 60 s steps, no density, wind or rivers, wetting and drying, one Manning friction of 0.025 everywhere, 369 days. Nodal factors are left at 1, so that what comes out is each place's own constants and the prediction applies the moon's 18.6 year cycle for its own date.
5. **Constants** (`harmonics.py`, on the cluster). Hourly levels and currents after the first three days, less the last 15 days: 351 days, fitted at every mesh point by least squares with 25 waves. Thirteen are raised by the sun and moon: Q1, O1, P1, K1, 2N2, MU2, N2, NU2, M2, L2, T2, S2 and K2. Twelve are made in shallow water: Mm, MSf, MO3, MK3, MN4, M4, MS4, S4, 2MN6, M6, 2MS6 and M8. Shallow water also makes a wave at MU2's speed and one at L2's (2MS2 and 2MN2); no fit can tell two waves of one speed apart, so they are counted under those names. The closest pair is T2 and S2, one turn apart in a year, which is why the run is a year; the fit is well conditioned (1.6).
6. **The site's file** (`scripts/build_currents.py`). The constants read onto a lattice: 110 m in the lower harbour and entrance, wider elsewhere. Places that dry at any hour of the run are left out, because a current with no water is not a current. Directions are turned from grid north to true north. Waves that nowhere reach 1 cm/s are dropped: Q1 and S4, which leaves 23. The lattice has 13,421 points with water at every tide, 25 fewer than under the ten-wave boundary: the fuller run's lowest tide at the gauge is 4 cm lower (1.33 m below mean level, against 1.29), so a little more ground dries. Each point's usual peak is stored beside its constants, and the file names a few places ("The run of the tide in the forecast", below).
7. **Prediction** (`src/breamfish/currents.py`, `harmonic.py`, hourly on the server). The standard library alone. Each local day is one file, written once; `currents.json` says which there are. The browser adds nothing up: it draws what is in the file.

Friction and the depths were set before the comparisons below and not changed after them. The boundary was changed once, on 5 December 2026: four waves were added that the gauge had shown to be missing. Their sizes and timings came from the atlas and the pull of the sun and moon alone; nothing was fitted to the gauge.

## How it compares

The run of 4 December 2026 (369 days in 4 h 35 min on one 32-core node), with fourteen waves at the open edge, fitted with the 25 waves. The site prints the same figures, from `tide_currents.json`. The constants before it are in the history of this file: a run of 188 days fitted with sixteen waves until 4 December 2026, then for a day a year with the ten-wave boundary fitted with 24.

**Level at Marsden Point**, against the same 25 waves fitted to the 1984 and 1985 gauge record. Over a year the two differ by 2.3 cm (root mean square). With the ten-wave boundary it was 4.1 cm.

| Wave | Model | Gauge |
|---|---|---|
| M2 | 0.883 m, 220.9° | 0.894 m, 221.1° |
| N2 | 0.180 m, 194.3° | 0.173 m, 197.8° |
| S2 | 0.132 m, 277.2° | 0.137 m, 279.2° |
| K1 | 0.070 m, 1.6° | 0.073 m, 358.8° |
| O1 | 0.021 m, 326.9° | 0.020 m, 328.1° |
| M4 | 0.010 m, 109.8° | 0.013 m, 147.3° |
| NU2 | 0.033 m, 196.9° | 0.034 m, 200.4° |
| MU2 | 0.026 m, 187.9° | 0.024 m, 190.7° |
| L2 | 0.019 m, 221.9° | 0.026 m, 261.5° |
| T2 | 0.011 m, 312.7° | 0.011 m, 313.4° |
| MSf | 0.003 m, 233.0° | 0.017 m, 218.3° |
| Mm | 0.003 m, 208.0° | 0.007 m, 37.5° |

What the 2.3 cm is made of:

- **The sixteen waves of the first fit: 1.6 cm**, as it has been since the first run.
- **L2** is the worst of the four waves added at the open edge: the right size to 7 mm and 40° early. That was expected ("Waves missing at the boundary", below). NU2, MU2 and T2 are within 3 mm of the gauge's.
- **MSf and Mm, the two slow waves, are 1.2 cm of it, and the gauge cannot judge them.** A gauge records the weather too. At slow speeds where there is no tide at all, this record has between 0.2 and 1.6 cm (0.9 cm at the middle of sixteen speeds tried). Its 0.7 cm at Mm's speed is inside that, and its 1.7 cm at MSf's is barely outside it.

One degree of M2 is two minutes. M4, the wave shallow water makes, is the worst of the large ones against this record: the right size to 3 mm, and about 40 minutes early. It is the wave that decides whether the flood or the ebb is the stronger. The record is forty years old, and LINZ's tide table, which is newer, does not show the same difference: see the next check.

**High and low waters, against LINZ's tide table for 2026** (`scripts/currents/highlow.py`). First done on 5 December 2026, after the constants were built. Nothing in the model was chosen with it.

LINZ's table for Marsden Point gives each high and low water of the year to the minute and to 0.1 m. LINZ makes it from its own constants for the port. The table's heading gives their reference date, 1 January 2016. It does not say which years of record they are from, and LINZ's page on its standard ports could not be read from here (it refuses automated requests). The model's tide was summed for 2026 minute by minute, and the table's 1,410 highs and lows were matched to the model's (all but the first and the last found one). The gauge record's constants were put through the same sum.

| | High waters | Low waters | Highs later than lows by |
|---|---|---|---|
| The model | 3.6 min early (spread 2.7), 0.8 cm lower | 3.1 min early (spread 2.2), 0.4 cm higher | -0.4 min |
| The model, with the gauge record's MN4, M4 and MS4 in place of its own | 1.8 min early | 4.9 min early | +3.2 min |
| The gauge record's own 25 waves | 1.3 min early (spread 2.8) | 3.3 min early (spread 2.3) | +2.0 min |
| The year with ten waves at the open edge | 3.4 min early (spread 5.7) | 3.0 min early (spread 5.6) | -0.4 min |

- **The model's highs and lows are both about three minutes early**, and its heights are within a centimetre on average. The table's heights are rounded to 0.1 m, so the spread of the heights (4 to 5 cm) is mostly the rounding.
- **The tide's lopsidedness matches LINZ's to half a minute.** In the table the tide rises for 375.7 minutes and falls for 369.6. In the model it is 375.3 and 370.0. By the gauge record's constants it is 377.7 and 367.6. How much longer the rise is than the fall is what M4 and its neighbours decide: without them the gauge record's constants give 372.6 and 372.7.
- **So LINZ's table has quarter-day waves much nearer the model's than the 1984 to 1985 record's.** With the record's three in place of its own, the model's highs come 3.2 minutes later than its lows against the table.
- **The fuller boundary halves the spread** of the timing, from 5.7 to 2.7 minutes. The decision of 5 December to take it up did not have this check.

What this does not test: the half of M4 that lifts highs and lows together. That would show only against a mean level known to a few millimetres, which heights to 0.1 m cannot give. Nor does it say why the two records differ. The gauge record's mean is 1.56 m above its zero, where LINZ gives mean sea level as 1.63 m above chart datum for 2026 and 2027; if the record's zero is chart datum, which is not known here, the sea stood 7 cm lower then. The seabed in the model is from surveys of 1999 to 2025, and the entrance is dredged. "M4's timing", below, takes this up.

**The last 15 days of the run, held out of the fit.** The constants rebuild the model's own current to 0.03 to 0.05 m/s at the entrance (root mean square) and its level at the gauge to 0.6 cm. The worst places are shallow edges near Northport and in the upper harbour, up to 0.15 m/s. This tests the fit, not the model. One fortnight is a small sample: held out a fortnight at a time over the whole year (`scripts/currents/fortnights.py`), the level at the gauge is rebuilt to 0.5 cm and the current off Home Point to 0.032 m/s.

**Speeds, averaged from surface to bottom.** "Ordinary" is the median, over a year, of the fastest in each 12.4 hours. Springs and neaps are the 95th and 5th percentile of the ebb's.

| Place | Fastest in 2026 | Ordinary flood | Ordinary ebb | Springs ebb | Neaps ebb |
|---|---|---|---|---|---|
| Off Home Point | 1.44 m/s | 0.60 | 1.02 | 1.36 | 0.68 |
| Channel off Marsden Point | 1.34 m/s | 0.37 | 0.95 | 1.25 | 0.67 |
| Off Northport | 1.02 m/s | 0.53 | 0.74 | 0.97 | 0.51 |
| Middle of Bream Bay | 0.07 m/s | 0.05 | 0.05 | 0.06 | 0.03 |

What has been published ([data-sources.md](data-sources.md)) is 1.1 to 1.3 m/s at springs at Marsden Point, up to 1.5 off Home Point, neaps about half of springs near the port, and an ebb stronger than the flood. The model agrees on Marsden Point and on the ebb, is under the top figure off Home Point, and its neaps are about half of its springs (0.51 to 0.68 against 0.97 to 1.36). Those figures come from other models and one study of the 1980s, at places only roughly the same, so this is a comparison and not a test. The ebb is not stronger everywhere: some places along the edge of the channel, such as about 1 km in from Home Point, have the stronger flood.

The fastest of 2026 is higher than it was under the ten-wave boundary (1.38 m/s off Home Point) and the ordinary tide is not. The added waves make the largest tides larger and the smallest smaller. One of them, L2, is 1.2 to 1.3 times its usual size through 2026 ("What the model will hold at these speeds", below).

**A measured current: MacDonald Bank, 1 and 2 June 2016** (`scripts/currents/measured.py`). First done on 5 December 2026, after the constants were built, so nothing in the model was fitted to it. Parsons and others (2018, [data-sources.md](data-sources.md)) kept a current meter for 28 hours on MacDonald Bank, a shallow bank inside the harbour, 3 km north-north-west of the Marsden Point gauge and 6 km in from Home Point. Its depth, speed and direction every ten minutes are in the paper's supporting file. It is the one measured current here that was found published as data. The model's nearest point that never dries is 32 m from the paper's position, which is given to about 100 m. The tide was larger than usual: 2.1 m at the gauge in the model, where an ordinary tide of 2026 is 1.8 m and springs 2.3.

| | Measured | Model |
|---|---|---|
| Fastest of each flood (three) | 0.15, 0.18, 0.16 m/s | 0.18, 0.19, 0.19 |
| Fastest of each ebb (two) | 0.29, 0.30 m/s | 0.22, 0.24 |
| The flood runs towards | 330° | 356° |
| The current turns (1 and 2 June, NZST) | 15:16, 21:10, 03:47, 09:30 | 15:25, 21:26, 03:50, 10:00 |

The measured speeds are means over 50 minutes, because single readings jump about (they reach 0.38 m/s on the ebb). The first flood and the last are cut short by the ends of the record.

- **Size.** The flood is right to within 0.03 m/s, the model a little over. The ebb is the stronger in both, as the paper says of the bank ("ebb dominated"), but the model's ebb is a fifth to a quarter under the measured at its fastest. Taken each along its own line, the two series are 0.05 m/s apart (root mean square) and go together (r 0.94).
- **Timing.** The model's current turns 3 to 30 minutes after the measured one: 15 minutes on average over four turns.
- **Direction.** 26° apart. The file does not say whether its bearings are from true north or from the meter's compass. A compass here points east of true north by about 20°, which is the way the gap goes and most of its size; that figure is from memory and was not looked up for 2016, so the gap is left as found.
- **The level, by the way.** The meter's depth follows the model's level at the gauge to 6 cm, with 0.99 of its range.

What this is worth: one day, at one place, on a bank where the tide runs at a fifth of its speed at the entrance. It says nothing of the channel, where the forecast's named places are. And three things are not known that could each account for part of what differs. The file does not say at what height the speed was taken, or whether it is the average over the depth, which is what the model gives. The meter had about 1.8 m of water over it when the model's sea is at its mean level, where the model's point has 1.4 m and the points within 100 m of it 1.2 to 1.7 m: the seabed differs, or the sea stood high on those two days. The wind of those two days was not looked up; the paper says the waves were under 5 cm.

How the file's times were read. It counts in "year days" and does not say from when or in which zone. Four readings were tried against the model's level (1 January as day 1 or day 0, New Zealand standard time or UTC). With 1 January as day 0 and New Zealand standard time, so that the record starts at noon on 1 June, depth and level are 6 cm apart; the other three leave 17 to 35 cm. The paper says June. This leans on the model's level keeping time, which LINZ's table (above) says it does to a few minutes.

**Friction.** The year was run at two other values, a fifth less and a fifth more, for information; neither was kept. All three of these runs had the ten-wave boundary, and each was fitted with 22 of the waves (all but NU2, T2 and Mm). The level is counted over the sixteen waves of the first fit, so that the waves missing at the open edge do not swamp it.

| Manning | Level against the gauge | M4 at the gauge (gauge: 1.34 cm) | Usual peak off Home Point | Marsden Point | Northport |
|---|---|---|---|---|---|
| 0.020 | 1.92 cm | 1.21 cm, 51 min early | 1.12 m/s (+5.4%) | 1.04 (+5.5%) | 0.80 (+4.0%) |
| 0.025 | 1.57 cm | 1.01 cm, 39 min early | 1.06 m/s | 0.99 | 0.77 |
| 0.030 | 1.65 cm | 0.81 cm, 28 min early | 1.00 m/s (-5.9%) | 0.93 (-5.7%) | 0.74 (-3.7%) |

- 0.025 is the closest of the three to the gauge, so it stays.
- The speeds at the entrance are known no better than about 6% either way, and in the open bay 1 to 2%. The time step adds about 2% ("What the two step runs showed").
- Friction alone cannot bring M4 to the gauge record's. More of it brings M4's timing closer and takes its size further off; less does the opposite. By LINZ's table (above) the rise is 6.1 minutes longer than the fall; at the three values the model has 3.8, 5.2 and 5.8 minutes, so the table is nearest 0.025 and 0.030.
- The forecast calls an hour slack under a quarter of the usual peak. Off Home Point 21.5%, 20.5% and 19.8% of the year is slack at the three values, so friction hardly moves it. In the channel off Marsden Point it is 34.6%, 29.1% and 24.0%, so there it does.
- On MacDonald Bank (above) the three years, like for like, turn 14 minutes before the measured current on average at 0.020, 23 minutes after it at 0.025 and 45 after at 0.030. Their ebbs peak at 0.24 to 0.26, 0.22 to 0.23 and 0.20 to 0.21 m/s against the measured 0.29 to 0.30; their floods at 0.21 to 0.22, 0.19 to 0.20 and 0.18 to 0.19 against 0.15 to 0.18. So the turn sits between 0.020 and 0.025, the ebb asks for less friction and the flood for more. One day on one bank decides nothing, and nothing was changed for it.
- The head of the harbour is more sensitive and has no gauge here to check it. In four-day runs of 29 November 2026 the range near Portland moved between 2.67 and 2.82 m.

**How the fit came to 25 waves.** The first fit, of 29 November 2026, had sixteen. On 3 December `harmonic.py` learned six more that shallow water makes: MSf, 2MS2, 2MN2, MO3, MK3 and S4. A trial fit of the 188-day run with all 22 rebuilt the 15 days held out better (the level at the gauge to 0.5 cm, from 0.9 cm). It also showed that the model had 0.5 cm at 2MS2's speed and 0.6 cm at 2MN2's, a quarter of what the gauge has there. The sun and moon raise waves of their own at those two speeds (MU2 and L2), and the model's open edge does not carry them. On 4 December the two were given those names, and NU2 and T2 were added, which makes 24. Mm was added on 5 December ("Taken up all the same, and one more wave", below).

### Waves missing at the boundary, and the rule for taking them up

Written on 4 December 2026, before the run it is about.

A year has now been run with the ten-wave boundary (369 days at Manning 0.025, 351 of them fitted). It says what the trial fit said. The model has 0.5 cm at MU2's speed and 0.6 cm at L2's, all of it made in shallow water, and nothing at NU2's or T2's. The gauge has 2.4 cm, 2.6 cm, 3.4 cm and 1.1 cm. Those four gaps are most of the difference between the model's level and the gauge's.

**What is added.** Four waves that the sun and moon raise.

- **T2**, from EOT20 itself: 1.1 cm along the open edge.
- **MU2, NU2 and L2**, which EOT20 does not carry. They are made the usual way (Munk and Cartwright 1966, in the straight-line form that [pyTMD](https://github.com/pyTMD/pyTMD) uses, read at commit 67db6bcb47 of 2 December 2026). A wave's constant, divided by the size of the pull that raises it, changes smoothly from one speed to the next. So a small wave is put on the straight line between its two neighbours. Along the open edge that gives MU2 2.6 cm (between 2N2 and N2), NU2 3.2 cm (between N2 and M2) and L2 1.4 cm (between M2 and S2).

Chosen here:

- **Which waves.** Only the waves near twice a day were looked at, because that is where the gauge showed the gap. Every one that the line gives more than 1 cm is in; the smallest the atlas itself carries is T2's 1.1 cm. Lambda2 comes to 0.4 cm and is left out. The atlas's J1, S1 and its long waves are still not used.
- **MU2 between 2N2 and N2.** pyTMD works from N2, M2 and S2 and reaches MU2 by carrying the line on from M2 through N2. Tried on 2N2, that gives 2.9 cm where the atlas has 2.2 cm. EOT20 has 2N2, so MU2 is taken between its own two neighbours.

**How far the line can be trusted.** Each of these is a wave the atlas has, left out and made from the others (`setup.py` prints the table; means along the open edge).

| Wave | Atlas | Made from | Comes to | Apart |
|---|---|---|---|---|
| N2 | 17.3 cm, 187° | 2N2 and M2 | 14.8 cm, 191° | 2.7 cm |
| 2N2 | 2.2 cm, 167° | N2 and M2, carried on | 2.9 cm, 167° | 0.7 cm |
| T2 | 1.1 cm, 306° | M2 and S2 | 0.8 cm, 264° | 0.8 cm |
| K2 | 3.2 cm, 264° | M2 and S2, carried on | 3.3 cm, 282° | 1.0 cm |

On the slow side of M2 the line is out by a sixth to a third of the wave. Those are harder tests than MU2 and NU2 face: N2 was made from waves 0.54 degrees an hour away on either side, and MU2 and NU2 each have a neighbour 0.07 away. Near S2 the line is poor. The sea here answers S2 a third as strongly as M2 (0.43 against 1.33, in the atlas), and T2, right beside S2, is missed by two thirds of its size. **L2 is the doubtful one.** It sits half way between M2 and S2, the longest reach of the three, and nothing here tests it. It is in because this is how it is usually made, and because the rule below can take it out.

**What the model will hold at these speeds.** Shallow water makes 2MS2 at MU2's speed and 2MN2 at L2's, and no fit can tell two waves of one speed apart. From this run on the fit has MU2 and L2 by those names, and what shallow water adds is counted with them: 24 waves, which are the 22 with those two renamed, and NU2 and T2. T2 is 0.041 degrees an hour from S2, one turn in a year, so only a year-long run can hold both (the 24-wave fit over 351 days has a condition of 1.6). The prediction gives MU2 and NU2 the moon's 18.6 year correction as M2 has it. L2's is larger and follows the lunar perigee: its factor runs between 0.6 and 1.3 over 4.4 years, is 1.2 to 1.3 through 2026, and is worked for each day. The shallow-water part at L2's speed gets that factor where it should get about 0.9. At the gauge that part is 0.6 cm, so the error is a quarter of a centimetre.

**The rule.** At the model's point for the Marsden Point gauge, unless said. The new year is set against the ten-wave year at the same friction, both fitted with the same 24 waves, and against the gauge record fitted with the same 24. "Apart" takes a wave's size and timing together: the length of the arrow from one to the other.

1. Each of MU2, NU2 and L2 is closer to the gauge's than the ten-wave year is at that speed (now 2.5 cm, 3.4 cm and 2.5 cm apart). One that is not closer is taken out of the boundary and the year is run again without it.
2. Over the 24 waves, the level differs from the gauge's by less than the ten-wave year's (now 4.0 cm, root mean square).
3. Over the sixteen older waves, it is no more than 0.1 cm worse (now 1.6 cm).
4. The 15 days held out are rebuilt no worse: the level at the gauge by no more than 0.1 cm (now 0.5 cm), the current off Home Point by no more than 0.005 m/s (now 0.040).

If 2, 3 or 4 fails with the waves that pass 1, the site's file is rebuilt from the ten-wave year. M4's size and timing are reported and decide nothing. The figures marked "now" are from the ten-wave year as first fitted, with 22 waves; it is being fitted again with the 24, and those are the figures that count.

**What is expected**, by rough arithmetic before the run: each made wave grows and is delayed in the harbour as its neighbours are (about 4% and 7°), and adds to what shallow water already makes there. That puts MU2 about 0.3 cm from the gauge's, NU2 about 0.2 cm and L2 about 1.6 cm. So L2 is expected to pass the rule and still be a poor match. The gauge's wave at L2's speed is as large for its pull as M2 and timed nearer S2 than M2, which is not what a smooth answer gives: most of it is likely made in shallow water, more of it than the model makes.

**What this does not test.** The gauge is what showed the gap, so a smaller gap at the gauge is no independent proof. What it does test is the size and timing of the made waves. Those came from the atlas and the pull alone: nothing was fitted to the gauge. The gauge's own L2 is uncertain by a few millimetres, because L2's factor went between 0.66 and 1.07 through the gauge's months (fitted as 2MN2 it has 2.2 cm, as L2 2.6 cm). And no current was measured, as before.

### What the run showed: by the rule, not taken up

4 December 2026. The year with fourteen waves at the open edge ran in 4 h 35 min. Both years were fitted with the 24 waves, and `scripts/currents/compare.py` prints what the rule asks for. The ten-wave year fitted with the 24 gave the same figures as with the 22, so the figures marked "now" above stand.

| Test | Ten-wave year | Fourteen-wave year | |
|---|---|---|---|
| 1. MU2, from the gauge's | 2.45 cm | 0.27 cm | passes |
| 1. NU2, from the gauge's | 3.39 cm | 0.21 cm | passes |
| 1. L2, from the gauge's | 2.50 cm | 1.65 cm | passes |
| 2. Level over the 24 waves | 4.01 cm | 2.23 cm | passes |
| 3. Level over the sixteen older waves | 1.57 cm | 1.59 cm | passes: 0.02 cm worse, 0.1 allowed |
| 4. Last 15 days, level at the gauge | 0.51 cm | 0.65 cm | **fails**: 0.14 cm worse, 0.1 allowed |
| 4. Last 15 days, current off Home Point | 0.040 m/s | 0.046 m/s | **fails**: 0.006 worse, 0.005 allowed |

The made waves came out as the arithmetic before the run said they would: 0.3, 0.2 and 1.6 cm from the gauge's were expected. T2, from the atlas, is 0.03 cm from the gauge's. M4 did not move (1.00 cm, 39 minutes early). The usual peak at the entrance is 1.3 to 1.7% lower with the fourteen (off Home Point 1.046 m/s against 1.063).

Test 4 fails, so by the rule the site's file is rebuilt from the ten-wave year. It was, on 4 December, fitted with the 24 waves. With that file the four waves stayed missing from the site's tide, and the model's level differed from the gauge's by 4.0 cm.

**What was looked at afterwards.** This was done after the result was known, so it decides nothing. It is here for whoever looks at the rule again.

- *The fit is not worse over the year.* Over the 351 days fitted, the 24 waves leave 0.53 cm of the ten-wave year's level at the gauge and 0.55 cm of the fourteen-wave year's; of the current off Home Point, 0.041 and 0.040 m/s.
- *The last 15 days are one fortnight of 24.* `scripts/currents/fortnights.py` holds out each 15 days of the run in turn and rebuilds it from the rest. Over all 24 the level at the gauge is rebuilt to 0.54 cm in the ten-wave year and 0.58 cm in the fourteen-wave year, and the current off Home Point to 0.042 and 0.041 m/s. The fourteen-wave year is the worse by more than the rule allows in 3 of the 24 for the level and 2 of the 24 for the current. The rule's fortnight is one of them both times, and for the current it is the worst of the 24. The difference swings slowly, about twice a year.
- *What both fits lack most* is a wave at 0.544 degrees an hour, once in 27.6 days: the beat of M2 and N2, which shallow water turns into a slow change of level and of the mean current. It is 0.4 cm of level at the gauge and 0.04 m/s of current off Home Point in both years, and `harmonic.py` does not know it. Fitted as one more wave it brings the current off Home Point, held out fortnight by fortnight, from 0.042 to 0.032 m/s. Not done here.

So test 4, as written, asked one fortnight to speak for the year, and that fortnight was an unlucky one for the fuller boundary. Whether to set the rule's verdict aside is the site owner's call, not this document's.

### Taken up all the same, and one more wave

5 December 2026. The site's owner read the table above and what was looked at afterwards, and decided to take the fuller boundary up: the rule's verdict on test 4 is set aside. That is the owner's judgement, not something the rule gave. The site's file is to be rebuilt from the fourteen-wave year.

**Mm goes into the fit at the same time.** It is the wave both fits lacked most: the beat of M2 and N2, once in 27.55 days. `harmonic.py` now knows it as a shallow-water wave, M2 less N2, the way MSf is S2 less M2. Its speed is the one tabulated for the moon's monthly wave (0.5443747 degrees an hour, NOAA's list, read 5 December 2026); the moon's own wave at that speed is not at the model's open edge.

How it is checked, written before the fourteen-wave year was fitted with it: Mm stays if, held out a fortnight at a time over the whole year (`fortnights.py`), the level at the gauge and the current off Home Point are both rebuilt better with the 25 waves than with the 24. This is not a blind test. A trial with a plain wave of that speed had already been seen to bring the current off Home Point from 0.042 to 0.032 m/s; the check is that the real code does the same.

**What came of it.** Both years were fitted again with the 25 waves.

- *Mm stays.* Held out a fortnight at a time, the fourteen-wave year's level at the gauge is rebuilt to 0.52 cm with the 25 waves, from 0.58 cm with the 24, and its current off Home Point to 0.032 m/s, from 0.041. The ten-wave year does the same (0.54 to 0.47 cm, 0.042 to 0.032 m/s).
- *The gauge cannot say whether the model's Mm is right.* At the gauge the model has 0.3 cm of it and the record 0.7 cm, nearly opposite in timing. But the record has as much as that at slow speeds where there is no tide ("How it compares"). Mm is in the fit because the model makes it, in the way it makes MSf, and because without it the constants leave out 0.04 m/s of the model's current off Home Point. No measurement here checks it.
- *The fuller boundary is still the worse rebuilt, by a little.* With the 25 waves the last 15 days are rebuilt to 0.59 cm at the gauge and 0.039 m/s off Home Point; the ten-wave year's to 0.46 cm and 0.034 m/s. Over all 24 fortnights it is 0.52 against 0.47 cm for the level, and 0.032 m/s for the current in both. What it gains is the level against the gauge: 2.3 cm in place of 4.1 cm.
- *The site's file* now holds 23 waves at 13,421 points and is 0.93 MB.

### M4's timing, and the rule for changing the model for it

Written on 5 December 2026, before the two runs it is about.

Against the 1984 to 1985 gauge record the model's M4 is 39 minutes early and a quarter too small (1.00 cm at 109.8°, where the record has 1.34 cm at 147.3°). Three things were looked at in what had already been run.

- **Where the model's M4 comes from.** In the open bay it is 0.3 cm at about 300°, which is what the atlas puts along the open edge. At the gauge it is 1.0 cm at 110°, nearly the opposite timing. So the harbour makes about 1.3 cm there and the wave from outside takes 0.3 cm of it away. A wrong wave from outside is unlikely to be the whole difference: by this arithmetic, which is not a run, it would have to be about 0.8 cm in the bay to close it, more than twice what the atlas has.
- **The other shallow-water waves.** MS4 and MN4 are early too, by 46° and 30°, and MS4 is half the record's size. M6, which friction makes, is right: 1.17 cm at 342.7°, where the record has 1.38 cm at 340.2°. So the three quarter-day waves differ from the record in the same way, which points to one cause, and it is not friction.
- **LINZ's tide table** ("How it compares"). By the table, the model's quarter-day waves are about right and the old record's are not.

So the old record and the newer table disagree about M4, and the model sides with the table. What changed in forty years is not known here. Two candidates are the sea's level and the seabed. Half of the harbour inside the entrance is tidal flat (52 of the 109 km² of the model's mesh there is above chart datum), so the tide's shape depends on how high the sea stands over the flats.

**The rule.**

1. The model is of the harbour as it is now. Nothing in it is changed to bring M4 nearer the 1984 to 1985 record's. The record stays the check for the waves near once and twice a day.
2. A change to the model is judged against LINZ's table as well as the record. To be taken up it must leave highs and lows no more than half a minute further from the table's, on average and in how much later highs are than lows, and leave the level over the thirteen waves the sun and moon raise no more than 0.1 cm further from the record's. And it must have a reason that does not come from either: a setting shown to be too coarse, or a figure someone has published.
3. Two runs of 33 days are made, for information.
   - **The sea of 1984 and 1985**: the same seabed with the sea 7 cm lower (`setup.py ... level=-0.07`). It asks whether a lower sea moves the model's M4 towards the old record's. It cannot be taken up, whatever it shows: the site predicts today's tide.
   - **Half the time step**: 30 seconds in place of 60 (`dt=30`). It tests the arithmetic. If M4 at the gauge moves by more than 0.1 cm, or the ordinary peak off Home Point by more than 1%, the 60 second step is too coarse. Then a year is run at 30 seconds, and the site's file is rebuilt from it if it passes 2.
4. Each run is set against the first 33 days of the year the site's file is from, which has the same start and the same open edge (`scripts/currents/trials.py`). Both are fitted the same way: the hours after the first three days, with thirteen waves (O1, K1, N2, M2, S2, Mm, MSf, MN4, M4, MS4, 2MN6, M6 and 2MS6). Thirty days cannot tell the others apart.

How far a 30-day fit can be trusted was tried on the year's own output. The first 30 days give M4 as 0.99 cm at 111.2°, where the whole year's 25-wave fit gives 1.00 cm at 109.8°. Four other stretches of 30 days gave 0.99 to 1.03 cm and 107.2° to 110.3°. So a run has to move M4 by more than about 0.05 cm to be seen at all.

### What the two runs showed

Both ran on 5 December 2026, each on one node: 25 minutes for the lower sea and 33 for the half step. Each is set against the first 33 days of the site's year, all three fitted with the thirteen waves (`scripts/currents/trials.py`). The peak off Home Point is this fit's, at the model's own point, so it is not the figure the site prints.

| | The site's year | Sea 7 cm lower | 30 second step |
|---|---|---|---|
| M4 at the gauge | 0.99 cm at 111.2° | 0.97 cm at 113.2° | 1.03 cm at 108.0° |
| M4, moved by | | 0.04 cm | 0.07 cm |
| M4, from the 1984 to 1985 record's | 0.79 cm | 0.76 cm | 0.85 cm |
| MN4 | 0.39 cm at 103.1° | 0.39 cm at 105.1° | 0.41 cm at 98.7° |
| MS4 | 0.34 cm at 213.2° | 0.33 cm at 215.6° | 0.36 cm at 209.5° |
| M6 | 1.14 cm at 345.5° | 1.19 cm at 343.8° | 1.15 cm at 346.9° |
| M2 | 88.01 cm at 221.4° | 88.02 cm at 221.3° | 87.96 cm at 221.4° |
| Ordinary peak off Home Point | 1.078 m/s | 1.070 (-0.7%) | 1.055 (-2.1%) |
| High waters, against the year's | | 0.07 min earlier | 0.08 min later |
| Low waters, against the year's | | 0.17 min earlier | 0.22 min later |
| The tide rises, falls | 374.9, 370.5 min | 375.0, 370.4 | 374.7, 370.6 |

**The sea of 1984 and 1985.** A sea 7 cm lower moves the model's M4 by 0.04 cm, which is less than a 30-day fit can see. It does turn M4 and its two neighbours the way of the old record, but by 2° of the 36° between them. So the sea's level is not why the old record's M4 differs from the model's. Of the candidates that leaves the seabed, which in the model is from surveys of 1999 to 2025 with a dredged entrance, and the record itself. Neither can be tested with what is here. Nothing is taken up, as the rule said.

**Half the time step.** M4 moved by 0.07 cm, under the rule's 0.1 cm, and away from the old record. High and low waters moved by a tenth and a fifth of a minute. The ordinary peak off Home Point fell by 2.1%, which is over the rule's 1%.

**The rule misread that line, and the year at 30 seconds has not been run.** The rule took a smaller step to be the more exact one, so that any change on halving it would show 60 seconds to be too coarse. That was written without reading the model's manual on the point. The manual (schism-dev.github.io, "Grid generation" and "Typical workflow", read on 5 December 2026 after the runs) says otherwise:

- The usual step is larger than ours: "100-400s step for barotropic applications".
- The model has "a somewhat opposite requirement" to other models: the step must be large enough for the mesh (a number it calls CFL over 0.4), "otherwise numerical diffusion in ELM would ruin your results". ELM is the way the model carries the water's momentum along.
- "For a given mesh, the errors changes with Δt in a nonlinear manner."

So a change on halving the step does not say which step is nearer the truth. Smaller can be worse. On this mesh, by the manual's own formula with the depth at mean sea level, 60 seconds passes on all but 0.1% of the elements and 30 seconds on all but 1.2%, both on drying flats; the entrance is far inside (23 at 60 seconds). At 15 seconds 41% of the area fails, which is the open bay. At 120 and 240 seconds every element passes. No reason for the 60 seconds was written down when it was chosen, on 29 November 2026. It is under the manual's usual range and inside its requirement.

**5. Added to the rule on 5 December 2026**, after the two runs above and before the two it is about. Two more runs of 33 days, at 120 and 240 seconds: both inside the manual's range. With the 30 and 60 second runs they show how the answer goes with the step.

- If at 120 seconds the ordinary peak off Home Point is within 1% of the 60 second year's and M4 at the gauge within 0.1 cm, the step makes too little difference to act on. The 60 seconds stays, and the spread over the four runs is added to what is not known of the speeds.
- If not, a year is run at 120 seconds, the smallest step inside the manual's range, and judged by 2. The manual's range is the published reason that 2 asks for. Whether the site's file is then rebuilt from it is put to the site's owner with both years' figures, because this rule has already misjudged once what a step trial shows.
- Nothing is taken up from a run of 33 days, and nothing because it brings M4 nearer either record.

### What the two step runs showed

Both ran on 5 December 2026, after 5 was written and pushed: 19 minutes at 120 seconds and 14 at 240. Set against the first 33 days of the site's year as before.

| Step | Ordinary peak off Home Point | M4 at the gauge | High waters, against the 60 second year's | Low waters |
|---|---|---|---|---|
| 30 s | 1.055 m/s (-2.1%) | 1.03 cm at 108.0° | 0.08 min later | 0.22 min later |
| 60 s, the site's | 1.078 | 0.99 cm at 111.2° | | |
| 120 s | 1.072 (-0.6%) | 0.96 cm at 114.3° | 0.20 min later | 0.04 min later |
| 240 s | 1.026 (-4.8%) | 0.87 cm at 121.5° | 0.55 min later | 0.19 min later |

- **By 5, the 60 seconds stays.** At 120 seconds the peak is within 1% of the year's (0.6%) and M4 within 0.1 cm (0.06 cm). Nothing is run for a year and nothing is rebuilt.
- **The peak is highest at 60 seconds and falls on both sides.** That is the manual's "nonlinear manner". Half the step and four times the step both give a slower entrance. So the first rule's reading, that the smaller step is the truer, would have taken 2% off the site's speeds for no reason.
- **What it adds to what is not known.** Over steps from half the site's to twice it, the ordinary peak off Home Point moves by 2%; at four times, by 5%. Friction's 6% either way is still the larger doubt.
- **M4 moves with the step, steadily.** It is smaller and later as the step grows: 1.03 cm at 108° with 30 seconds, 0.87 cm at 122° with 240. At 240 seconds it is 0.12 cm nearer the old record's than the site's is. That is the arithmetic smoothing the wave, not the harbour, and by the rule nothing is taken up because it brings M4 nearer a record. It does say that M4's timing in the model is known no better than about 3° either way from this cause, which is 3 minutes.

**Where this leaves M4.** The sea's level does not account for the old record's M4, nor does the time step, nor friction; the open edge would need more than twice the atlas's M4. The model agrees with LINZ's table for 2026. Nothing more is done until there is a modern level record to set it against. The regional council has one; whether it may be used has not been asked.

## The run of the tide in the forecast

Since 3 December 2026 the panel gives the tidal current at one named place for each area of the forecast, hour by hour, and the best hours named beside each day leave slack water out. On trial, like the layer. `src/breamfish/tiderun.py` makes it; the limits are `config.TIDE_RUN`.

**Usual peak.** For every point of the lattice: the median, over a year of quarter hours, of the fastest current in each tide of 12.4 hours, flood or ebb. It is worked out from the constants as stored, with the moon's 18.6 year cycle left at its middle, so it belongs to no one year. That is why Home Point's is 1.03 m/s here and 1.02 in the table above, which is for 2026 and for the model's own nearest point.

**An hour** is the average of the current at four moments, a quarter of an hour apart, from half an hour before to half an hour after. So an hour that holds the turn of the tide comes out slow, though slack water is short. Its speed is the average of the speeds. Its direction is where the water went on the whole.

**Share and class.** The hour's speed over the place's usual peak is its share. Under 0.25 the hour is slack: the site owner's rule, from fishing here ("under about a quarter of the place's usual peak"). From 0.5 it is running; between the two it is moving. The 0.5 was chosen here. Flood or ebb is which way the water went along the flood's bearing, and the flood's bearing is the way the water goes, on the whole, while the level at Marsden Point rises.

**Not rated.** A place whose usual peak is under 0.2 knots (about 0.1 m/s) is not rated, because there wind and ocean currents are often the larger part ("What it leaves out"). Chosen here. 6,273 of the lattice's 13,421 points pass it: the harbour, the entrance and a little way out. The open bay does not.

| Place | Stands for | Usual peak | The flood runs to | Rated |
|---|---|---|---|---|
| Off Home Point, in the channel | Harbour entrance and Urquharts Bay | 1.03 m/s (2.0 kn) | 350° | yes |
| The channel off Marsden Point | | 0.98 m/s (1.9 kn) | 294° | yes |
| Off Northport | | 0.80 m/s (1.6 kn) | 297° | yes |
| The middle of Bream Bay | Inner bay | 0.05 m/s (0.1 kn) | 233° | no |
| The outer bay, north of the Hen | Outer bay | 0.08 m/s (0.15 kn) | 231° | no |

So of the three areas only the entrance has its tide rated. For the other two the panel says the tide is weak there, and their best hours go by comfort alone.

**The best hours of a day** (`conditions.best_window`) are the longest run of daylight hours still to come that are rated good for comfort with the tide not slack; failing that, fair. Only if the tide is slack through every such hour is comfort taken alone, and the panel says so. This moved from the browser to the pipeline: the browser only words it.

**Wind against tide.** The comfort rating lowers an hour at the entrance when wind or waves meet a strong ebb. The ebb used to be judged from the level alone (falling 0.25 m an hour or faster). Now a modelled ebb at half its usual peak or more counts too. Either is enough, so the model can add the warning but cannot take it away. In the week of 3 December 2026, with the constants of that day, the level marked 60 hours as a strong ebb and the model 61, 51 of them the same.

**What was looked at.** On a spring day (27 December 2026) and a neap day (19 December) every hour that holds a turn of the modelled current off Home Point is one the panel calls slack. On the spring day those are the only slack hours; on the neap day two more hours, each beside a turn, are slack too. In the week of 3 December 39 of 192 hours there are slack, 70 moving and 83 running. Counted again on 5 December 2026 with the constants from the fuller boundary: the first constants gave 44, 65 and 83.

**What is not known.**

- In the model the current off Home Point turns about half an hour after high water at Marsden Point and 40 to 80 minutes after low water. No measurement of a current at the entrance says whether that is right. On a bank 6 km inside, on the one day that was measured, the model's turn came 3 to 30 minutes late ("A measured current"). The wave that sets it (M4) is the one where the model is furthest from the 1984 to 1985 gauge record, though not from LINZ's tide table ("How it compares").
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
uv run python scripts/currents/setup.py 30 369 0.025               # tasks, days, friction; `ten` after them writes the first boundary
```

Copy `data/currents/run/` to the cluster and run it ("The tide model" in the cluster repository's runbook), then `harmonics.py` there, then:

```bash
uv run python scripts/currents/compare.py new=data/currents/constants.npz   # against the gauge; more than one file to compare runs
uv run python scripts/currents/highlow.py data/cache/linz_marsden_point_2026.csv new=data/currents/constants.npz   # against LINZ's high and low waters
uv run python scripts/currents/measured.py data/currents/constants.npz S1.txt   # against the current measured on MacDonald Bank; the file is the paper's, see the script
uv run python scripts/currents/check.py data/currents/constants.npz data/currents/about.json
uv run python scripts/build_currents.py data/currents/constants.npz data/currents/about.json
```
