# Typhoon scorecard: AI models vs ECMWF IFS, 2026 storms in PAR

Run 2026-12-11 on 14 storms that reached tropical-storm strength inside the
Philippine Area of Responsibility in 2026 (NOKAEN to CEMPAKA), every 00 and 12
UTC forecast start while the storm was a tropical depression or stronger
(194 starts). Best track: IBTrACS v04r01, provisional for 2026 (JTWC working
best tracks: positions, 1-minute winds, pressures). All AI models here were
started from the same IFS analysis, and every model was tracked with the same
tracker (`typhoon/tracker.py`) on 0.25 deg, 6-hourly fields.

Our tracker agrees with ECMWF's own tracker on the same runs: median 10 km
apart for IFS, 13 km for AIFS (`tracker_check.csv`).

## Track error (km), same cases for all six models

| Model | 24 h | 48 h | 72 h | 96 h | 120 h |
|---|---|---|---|---|---|
| IFS | 59 | 115 | 143 | 252 | 354 |
| AIFS | 52 | 86 | 139 | 219 | 284 |
| GraphCast | 48 | 79 | 104 | 156 | 191 |
| Pangu | 57 | 92 | 133 | 216 | 269 |
| FourCastNet v2 | 61 | 98 | 145 | 238 | 297 |
| Aurora | 50 | 88 | 141 | 228 | 311 |

Cases per lead (storm x start): 24 h: 104, 48 h: 88, 72 h: 64, 96 h: 51, 120 h: 35.
Pangu and Aurora are missing about 50 starts in the NOAA archive, so this
all-model sample is smaller than each model's own.

## Track error difference vs IFS (km, negative = better), 95% interval

Each model paired with IFS on every case both have; interval from resampling
whole forecast starts.

| Model | 24 h | 48 h | 72 h | 96 h | 120 h |
|---|---|---|---|---|---|
| AIFS | -9 [-15, -3] (n=164) | -34 [-48, -21] (n=136) | -25 [-47, -2] (n=106) | -38 [-94, +20] (n=87) | -78 [-132, -16] (n=64) |
| GraphCast | -9 [-17, -2] (n=149) | -44 [-57, -31] (n=127) | -52 [-76, -30] (n=97) | -98 [-138, -65] (n=80) | -116 [-183, -49] (n=60) |
| Pangu | -2 [-9, +6] (n=111) | -28 [-42, -12] (n=93) | -21 [-55, +9] (n=72) | -24 [-95, +47] (n=56) | -14 [-137, +125] (n=40) |
| FourCastNet v2 | +3 [-4, +11] (n=159) | -18 [-32, -5] (n=137) | -10 [-34, +15] (n=103) | -29 [-68, +7] (n=85) | -49 [-110, +8] (n=63) |
| Aurora | -7 [-14, +1] (n=109) | -29 [-45, -14] (n=91) | -10 [-39, +17] (n=71) | -26 [-62, +15] (n=54) | -37 [-96, +32] (n=38) |

## Intensity bias, same cases

Centre pressure bias (hPa, + = too weak):

| Model | 24 h | 48 h | 72 h | 96 h | 120 h |
|---|---|---|---|---|---|
| IFS | +4.6 | +3.8 | +5.5 | +4.4 | +1.4 |
| AIFS | +9.0 | +10.4 | +13.1 | +12.0 | +7.9 |
| GraphCast | +8.7 | +10.6 | +13.3 | +13.0 | +9.5 |
| Pangu | +12.4 | +13.6 | +17.3 | +17.2 | +15.1 |
| FourCastNet v2 | +13.2 | +15.4 | +19.9 | +20.0 | +18.1 |
| Aurora | +9.3 | +11.7 | +16.8 | +19.4 | +22.5 |

Maximum 10 m wind bias (m/s, - = too weak):

| Model | 24 h | 48 h | 72 h | 96 h | 120 h |
|---|---|---|---|---|---|
| IFS | -6.3 | -6.7 | -7.8 | -7.0 | -6.6 |
| AIFS | -12.0 | -13.5 | -16.2 | -15.6 | -14.0 |
| GraphCast | -11.8 | -13.7 | -16.3 | -15.9 | -14.7 |
| Pangu | -12.2 | -13.4 | -16.4 | -15.7 | -15.1 |
| FourCastNet v2 | -13.4 | -15.4 | -18.8 | -18.8 | -17.8 |
| Aurora | -11.5 | -13.4 | -17.3 | -18.5 | -19.9 |

## What this says

- **Track: every AI model beats IFS at 48 h, and GraphCast is best at every lead.**
  GraphCast's error is about 30% lower at 72-120 h (104 vs 143 km at 72 h,
  156 vs 252 km at 96 h), and its gain over IFS is clear of zero at every lead.
  AIFS's gain is significant at 24-72 h and 120 h. Pangu, FourCastNet and
  Aurora gain clearly only at 48 h, and beyond that their intervals include zero.
- **IFS is too slow.** Its along-track error is -82 km at 72 h and -157 km at
  96 h (it lags the real storm). The AI models lag much less, and that
  explains most of their gain. Cross-track errors are similar.
- **Intensity: IFS is clearly best, and the AI models are far too weak.** The
  AI storms are 9-20 hPa too shallow and their winds are 12-19 m/s too weak,
  against IFS's 4-6 hPa and 6-8 m/s. No 0.25 deg model resolves a typhoon's
  core, but the AI models, trained to minimise average error, smooth it the
  most. FourCastNet and Aurora also fill the storm fastest with lead time.
- **Ensembles (`summary_ensembles.csv`):** the IFS ENS mean improves on IFS
  only a little (14 km at 72 h). AIFS deterministic is as good as or better
  than the AIFS ENS mean on track.
- **Caveats:** 14 storms is a small, correlated sample, and the 96-120 h rows
  rest on 35-51 cases. 2026 best tracks are provisional. Winds from a 0.25
  deg grid are not comparable to 1-minute best-track winds, so read wind
  biases as relative between models.

## Rain (24 h totals within 500 km of the storm, vs NOAA CMORPH)

Only IFS, AIFS and GraphCast forecast rain. CMORPH daily data on NCEI stops at
July 2026 (as of 16 Dec), so this covers the January-July storms only (NOKAEN,
PENHA, HAGUPIT, JANGMI, MEKKHALA, HIGOS, early BAVI): 38 day-1 cases down to 19
on day 5, 00 UTC starts. Rerun `rain.py` when NCEI posts August-November.

| Day | Model | MAE (mm) | Mean ratio | CSI >=50 mm | CSI >=100 mm |
|---|---|---|---|---|---|
| 1 | aifs | 11.8 | 0.94 | 0.57 | 0.46 |
| 1 | graphcast | 14.0 | 0.74 | 0.45 | 0.26 |
| 1 | ifs | 13.4 | 0.94 | 0.52 | 0.42 |
| 2 | aifs | 13.0 | 0.93 | 0.56 | 0.44 |
| 2 | graphcast | 13.6 | 0.89 | 0.54 | 0.42 |
| 2 | ifs | 15.8 | 0.93 | 0.46 | 0.39 |
| 3 | aifs | 13.9 | 0.94 | 0.55 | 0.44 |
| 3 | graphcast | 14.0 | 0.90 | 0.54 | 0.44 |
| 3 | ifs | 18.6 | 0.94 | 0.39 | 0.34 |
| 4 | aifs | 16.1 | 0.92 | 0.48 | 0.43 |
| 4 | graphcast | 15.9 | 0.87 | 0.47 | 0.40 |
| 4 | ifs | 19.8 | 0.85 | 0.35 | 0.33 |
| 5 | aifs | 18.2 | 0.92 | 0.43 | 0.37 |
| 5 | graphcast | 18.8 | 0.88 | 0.39 | 0.34 |
| 5 | ifs | 21.8 | 0.85 | 0.35 | 0.32 |

- AIFS has the smallest error and the best heavy-rain hit score (CSI) on
  days 1-3; by days 4-5 AIFS and GraphCast are about level.
- GraphCast is too dry on day 1 (mean 0.74 of observed, and it forecasts
  100 mm days a third as often as they happen), then catches up.
- IFS's error grows fastest: from day 2 it has the largest MAE and the lowest
  CSI at 50 mm.
- 7 storms, mostly over sea, and satellite rain itself has large errors in
  heavy rain: treat this as a first look.

## Files

- `summary.csv`: all-model homogeneous scores by lead (track, along/cross
  track, pressure and wind bias and MAE, share of cases where the model kept
  the storm).
- `skill_vs_ifs.csv`: each model vs IFS, paired, with intervals.
- `summary_ensembles.csv`, `skill_ensembles_vs_ifs.csv`: IFS, AIFS and their
  ensemble means (ECMWF's published tracks).
- `per_storm_72h_track_km.csv`, `errors.csv.gz` (every case), `tracker_check.csv`,
  `track_intensity.png`.
- `rain_summary.csv`: rain scores (server run, see below).

## Reproduce

```bash
sbatch -p cpu -D . -c 8 --mem 32G typhoon/run_scorecard.sh
# or by hand: besttrack.py -> fetch_fields.py -> ecmwf_tracks.py -> score.py -> rain.py
```
This run fetched fields with `TYPHOON_RAIN=0 TYPHOON_MAX_LEAD=168` (about 9 GB).
