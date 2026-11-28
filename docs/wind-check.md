# The 1 km wind forecast against measured wind

How our own 1 km wind forecast (run on the cluster; see "Where a cluster helps" in [roadmap.md](roadmap.md)) compares with the public forecast the site has always drawn, against wind that was measured. The cluster reruns this every day after the night's forecast and publishes it next to the forecast as `wind/check.md`; this page is a copy taken by hand, with what it means.

## How it is made

- **Measured wind**: Whangarei Aerodrome (WMO 93057), hourly, from the synoptic reports Ogimet archives; and Northport's stations in the harbour, every ten minutes since 28 November 2026. None of these is over the open bay: the aerodrome is inland at the head of the harbour, 38 m up, and Northport's are in or beside the harbour. They test both forecasts at the bay's edge.
- **Our forecast**: the scheduled runs, and hindcasts: the same model started from the GFS forecasts of past days, so that it can be scored against wind already measured.
- **The public forecast**: Open-Meteo's own record of its earlier forecasts (its Previous Runs service).
- **Lead day 0**, for ours, is the day the forecast began (UTC), lead day 1 the next: for a forecast begun at 00 UTC, day 1 is 24 to 47 hours ahead. Only hours where both forecasts and a measurement exist are used.
- **The leads are not the same, and it favours the public forecast.** [Its documentation](https://open-meteo.com/en/docs/previous-runs-api) (read 29 November 2026) says previous day 1 and 2 are what was forecast a fixed 24 and 48 hours before the hour. Ours, in the same bands, is up to 23 hours older. It does not say how day 0 is put together for past hours; it is likely from newer runs than ours too. An earlier copy of this page said the two were compared at the same lead. That was wrong.
- The script, with every definition, is `check-wind.py` in the cluster repository.

## Result so far (29 November 2026, nine forecasts)

The six hindcasts for 22 to 27 November and three of the cluster's own runs (27 and 28 November), against wind measured from 22 to 28 November. The table was made at 23:17 UTC on 28 November.

**No better than the public forecast, and not clearly worse.**

- **Over all stations**, ours has a slightly smaller vector error on every lead day (3.7, 4.0 and 4.2 kn against 3.8, 4.2 and 4.6) and a speed error the same or 0.2 kn larger (1.7, 1.6 and 1.8 against 1.5, 1.4 and 1.8). Differences this small mean nothing yet.
- **Ours blows too light** by 0.7 to 1.0 kn. The public forecast is also too light, by 0.2 to 0.7.
- **At Whangarei Aerodrome**, which is most of the hours on day 0 and over half of them after, ours gets the direction worse on days 1 and 2: 40° and 48° out, against 30° and 31°.
- **In the harbour** it is mixed. By vector error the public forecast is closer at Berth 2, Marsden Pt Lead and One Tree Point on day 0. Ours is closer at Portland on every day and, on day 2, at all four stations. All of it is about one day of measurements: they began on 28 November, and a count such as 41 hours is the same hours met by several forecasts.

What this cannot say: it is one week of mostly light wind, the forecasts overlap so many of the hours are the same weather counted more than once, and none of the stations is on the open bay or under Bream Head, where a finer model ought to help most. Where the leads differ, the public forecast has the advantage (above).

| Station | Lead day | Hours | Forecast | Bias kn | Speed error kn | Vector error kn | Direction error ° (hours) |
|---|---|---|---|---|---|---|---|
| **All stations** | 0 | 258 | ours, 1 km | -0.9 | 1.7 | 3.7 | 28 (103) |
| **All stations** | 0 | 258 | public, Open-Meteo | -0.7 | 1.5 | 3.8 | 30 (103) |
| **All stations** | 1 | 356 | ours, 1 km | -0.7 | 1.6 | 4.0 | 33 (131) |
| **All stations** | 1 | 356 | public, Open-Meteo | -0.6 | 1.4 | 4.2 | 33 (131) |
| **All stations** | 2 | 180 | ours, 1 km | -1.0 | 1.8 | 4.2 | 39 (75) |
| **All stations** | 2 | 180 | public, Open-Meteo | -0.2 | 1.8 | 4.6 | 30 (75) |
| Berth 2 | 0 | 18 | ours, 1 km | -1.8 | 2.0 | 3.6 | 22 (8) |
| Berth 2 | 0 | 18 | public, Open-Meteo | -0.9 | 1.9 | 3.3 | 17 (8) |
| Berth 2 | 1 | 41 | ours, 1 km | -0.9 | 1.7 | 3.5 | 16 (11) |
| Berth 2 | 1 | 41 | public, Open-Meteo | -0.7 | 1.5 | 3.6 | 16 (11) |
| Berth 2 | 2 | 15 | ours, 1 km | -0.7 | 1.5 | 3.5 | 11 (5) |
| Berth 2 | 2 | 15 | public, Open-Meteo | +0.7 | 2.6 | 5.7 | 19 (5) |
| Marsden Pt Lead | 0 | 18 | ours, 1 km | -0.8 | 1.6 | 3.1 | 16 (9) |
| Marsden Pt Lead | 0 | 18 | public, Open-Meteo | -0.7 | 1.0 | 1.9 | 6 (9) |
| Marsden Pt Lead | 1 | 41 | ours, 1 km | -0.1 | 1.5 | 3.8 | 28 (14) |
| Marsden Pt Lead | 1 | 41 | public, Open-Meteo | -0.5 | 1.2 | 3.3 | 25 (14) |
| Marsden Pt Lead | 2 | 15 | ours, 1 km | +0.4 | 1.7 | 3.5 | 19 (6) |
| Marsden Pt Lead | 2 | 15 | public, Open-Meteo | +0.8 | 2.6 | 5.3 | 22 (6) |
| One Tree Point | 0 | 18 | ours, 1 km | -1.5 | 2.1 | 4.0 | 21 (5) |
| One Tree Point | 0 | 18 | public, Open-Meteo | -1.7 | 1.7 | 3.3 | 8 (5) |
| One Tree Point | 1 | 41 | ours, 1 km | -0.3 | 1.5 | 3.1 | 16 (10) |
| One Tree Point | 1 | 41 | public, Open-Meteo | -1.3 | 1.7 | 3.7 | 25 (10) |
| One Tree Point | 2 | 15 | ours, 1 km | -0.5 | 1.6 | 3.7 | 16 (4) |
| One Tree Point | 2 | 15 | public, Open-Meteo | -0.8 | 2.0 | 4.6 | 7 (4) |
| Portland | 0 | 18 | ours, 1 km | +0.3 | 1.3 | 3.4 | 17 (3) |
| Portland | 0 | 18 | public, Open-Meteo | -1.5 | 1.7 | 3.9 | 63 (3) |
| Portland | 1 | 41 | ours, 1 km | -0.5 | 1.1 | 3.2 | 18 (12) |
| Portland | 1 | 41 | public, Open-Meteo | -1.1 | 1.6 | 6.2 | 88 (12) |
| Portland | 2 | 15 | ours, 1 km | -0.6 | 1.9 | 3.2 | 10 (4) |
| Portland | 2 | 15 | public, Open-Meteo | -0.8 | 2.0 | 4.9 | 51 (4) |
| Whangarei Aerodrome | 0 | 186 | ours, 1 km | -0.9 | 1.7 | 3.8 | 31 (78) |
| Whangarei Aerodrome | 0 | 186 | public, Open-Meteo | -0.5 | 1.5 | 4.1 | 34 (78) |
| Whangarei Aerodrome | 1 | 192 | ours, 1 km | -1.0 | 1.6 | 4.4 | 40 (84) |
| Whangarei Aerodrome | 1 | 192 | public, Open-Meteo | -0.4 | 1.4 | 4.1 | 30 (84) |
| Whangarei Aerodrome | 2 | 120 | ours, 1 km | -1.3 | 1.9 | 4.6 | 48 (56) |
| Whangarei Aerodrome | 2 | 120 | public, Open-Meteo | -0.2 | 1.6 | 4.4 | 31 (56) |
