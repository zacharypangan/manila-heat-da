# Stages 2-3 results, iteration 2 (10 Dec 2026, Slurm job 217, commit 356a5b7)

**At a place with no station, the time-corrected forecast plus optimal
interpolation of the other stations is the best estimate so far: day 1 heat
index error at 14:00 PHT falls from 2.0-3.3 C (raw) to 1.4-1.7 C.** Each
station was held out in turn and never used for its own estimate; 2024-2026
hot seasons, 722 cases per row.

| estimate (day 1, 14:00 PHT) | AIFS MAE | IFS ENS mean MAE | IFS ENS mean Danger POD |
|---|---|---|---|
| raw forecast | 2.01 | 3.26 | 0.00 |
| background: time correction | 1.93 | 1.84 | 0.27 |
| **analysis: time correction + OI** | **1.74** | 1.65 | 0.36 |
| background: time + place (shrunk) | 3.53 | 1.65 | 0.32 |
| **analysis: time + place + OI** | 3.38 | **1.43** | 0.44 |

- **Assimilation helps every time.** OI cuts heat index error by about 0.2 C
  on average and by 0.3 C at NAIA, using only the other stations.
- **OI settings:** a 20-40 km length scale with error ratio 0.25 is best (1.71
  AIFS, 1.62 IFS mean); live now uses L = 20 km, r = 0.25.
- **The place term is fragile.** With 2-3 training stations it helps IFS but
  wrecks AIFS at coastal Sangley Point (+8 C). It is off in the live pipeline
  until there is better spatial training data (satellite surface temperature).
- **Cycling** (carrying the start-time innovation into the forecast) helps
  AIFS a little (day 1 MAE 1.54 to 1.46, day 3 1.68 to 1.61) and is neutral
  for IFS.
- **Weak spot:** Danger-level hits at unobserved places are still only
  35-47%.

Iteration 1 (job 216) used a weakly penalised place term and gave 4-14 C
errors at held-out stations; that is what prompted the shrinkage.

Live pipeline: first map made from the 9 Dec 12z AIFS run with a NAIA METAR
analysis at 06 UTC 10 Dec (innovation T -0.7 C, Td +1.3 C). Sangley Point
sent no METARs. The map shows 36-38 C over most of Metro Manila.

# Iteration 3 (10 Dec 2026, Slurm job 218, commit cbe4f93)

**The MODIS surface-temperature layer made things worse; land cover remains
the best place layer, and only for IFS. Tuning the Danger alert threshold is
the clear win.** Held-out station, day 1, 14:00 PHT, 722 cases per row.

| estimate | AIFS MAE | IFS ENS mean MAE | IFS mean CSI at 42 C | IFS mean CSI, tuned threshold |
|---|---|---|---|---|
| raw forecast | 2.01 | 3.26 | 0.00 | 0.36 |
| time + OI | **1.71** | 1.62 | 0.31 | 0.47 |
| time + LST fitted + OI | 2.06 | 2.02 | 0.17 | 0.42 |
| time + LST prior (0.3 x anomaly) + OI | 5.74 | 5.54 | 0.19 | 0.22 |
| time + land cover + OI | 3.37 | **1.40** | 0.44 | **0.55** |

- **Why LST failed:** satellite surface temperature is not air temperature.
  NAIA's cell (runways, +13.9 K anomaly) is hottest at the surface but not in
  the air; Sangley's cell is mostly water with only 6 clear composites. With 3
  usable stations there is no way to learn the right slope.
- **Tuned alerts:** issuing Danger alerts at a lower forecast level (about
  40.5-41 C instead of 42 C, chosen on other seasons) lifts the hit rate to
  about 0.7-0.75 with a false alarm ratio of 0.3-0.55. Best: IFS ENS mean +
  land cover + OI, CSI 0.55 (POD 0.74, FAR 0.31).
- **Cycling** helps AIFS a little on every day (day 1 MAE 1.54 to 1.46) and is
  neutral for IFS.

Live default stays AIFS + time correction + OI (no place layer). The best
model for Danger days is IFS ENS mean + land cover + OI with a ~40.75 C alert
threshold; switching live to it is the next step to try.

## Stage 5: ensemble (EnKF-style) assimilation vs OI (Slurm job 223, Dec 2026)

`heatda/enkf.py`, `analysis/evaluate_enkf.py`. IFS ENS mean background, 2024-2026 hot
seasons, each station held out in turn, settings picked on the other seasons.

| background | estimate | day-1 14:00 HI MAE | bias | POD / FAR at 42 C | CSI, tuned threshold |
|---|---|---|---|---|---|
| land cover | background only | 1.65 | -0.96 | 0.32 / 0.16 | 0.51 |
| land cover | OI (current) | 1.40 | -0.71 | 0.48 / 0.16 | 0.55 |
| land cover | EnKF (51 members) | 1.40 | -0.59 | 0.53 / 0.22 | 0.51 |
| land cover | hybrid EnKF + OI | 1.39 | -0.61 | 0.53 / 0.21 | 0.52 |

- The ensemble does not beat OI yet. It moves more heat to unobserved places (less cool
  bias, more hits) but also raises more false alarms. At NAIA OI stays slightly better (1.17 vs 1.20).
- The 2 m ensemble is badly under-spread: T spread 0.54 C against a background error of
  1.57 C at 14:00, so the tests always pick inflation 16-64. With 3 stations 5-15 km apart
  and 0.25 deg members, the ensemble's spatial patterns add little over exp(-r/20 km).
- Cycling at known stations: weights fitted per lead on past seasons are best (day-2 MAE
  1.43 vs 1.48 for the old 12 h decay, 1.49 EnKF time covariance). The live map now uses them.
- When the ensemble could earn its place: calibrated spread (e.g. inflation fitted to
  innovations, or AIFS ENS), more observations (PAGASA AWS, citizen stations), or a
  1 km ensemble from perturbing the background model.

## Stage 5b: fixing the ensemble spread (Slurm job 227, Dec 2026)

Two fixes for the under-spread 2 m ensemble, same held-out-station test (day-1 14:00 HI, land-cover background):

| estimate | 2024-26, IFS ENS | 2026 only, IFS ENS | 2026 only, AIFS ENS |
|---|---|---|---|
| OI (current) | MAE 1.40, CSI 0.44 | 1.40, 0.47 | 1.40, 0.47 |
| EnKF, one inflation factor | 1.40, 0.46 | 1.41, 0.51 | 1.43, 0.54 |
| EnKF, spread rescaled to station error | **1.36, 0.48** | 1.42, 0.51 | 1.44, 0.46 |
| hybrid, spread rescaled | 1.37, 0.48 | 1.41, 0.49 | 1.42, 0.47 |

(CSI at the fixed 42 C level; 2026-only settings picked month-out.)

- Rescaling each case's member spread to the error size measured at the stations (keeping the
  ensemble's day-to-day patterns) is the first ensemble variant to beat OI over three seasons,
  with the same setting picked in every season (lambda 2, univariate). The gain (0.04 C MAE, +0.04 CSI)
  is small and within what 3 stations can resolve.
- AIFS ENS (fetched for Mar-May 2026 with analysis/fetch_aifs_ens.py) has twice the IFS spread
  (0.86 vs 0.42 C at day 1, error 1.49 C) but did not beat OI on MAE in the one season available.
- Decision: OI stays live. Revisit the rescaled EnKF once more stations are added; it is the
  candidate to put live.

# Citizen stations in the OI (16 Dec 2026, Slurm job 230, commit 7e147eb)

**Adding the 6 CWOP citizen stations from MADIS (obs/README.md) to the OI cuts
day 1 heat index error at held-out official stations from 1.40 to 1.30 C
(bias-corrected) or 1.23 C (raw) for the best setup, IFS ENS mean + land cover.**
Same 722 cases as before; each official station held out in turn; the citizen
stations only add innovations (they never train the background). L = 20 km,
official error ratio 0.25, citizen ratio 1 unless noted. E0758's dew point is
left out (about 4 C too moist).

| estimate (day 1, 14:00 PHT) | AIFS (time) MAE | IFS mean (land cover) MAE | IFS mean CSI tuned |
|---|---|---|---|
| OI, official stations only | 1.71 | 1.40 | 0.55 |
| + citizen, bias-corrected (r 0.25-2) | 1.66-1.67 | 1.30-1.33 | 0.57-0.58 |
| + citizen, no bias correction | **1.56** | **1.23** | **0.61** |

- The gain shows at every official station (IFS mean, land cover): NAIA
  1.17 to 0.93, Science Garden 1.14 to 1.05, Sangley 1.91 to 1.73.
- The citizen error ratio barely matters (0.25 to 2).
- **Raw beats bias-corrected.** The correction is "citizen minus background"
  on other seasons, and the background itself runs about 0.7 C cold at
  unobserved places, so the correction removes some real signal along with the
  sensor offsets. A correction against nearby official stations, or one
  learned jointly with the background, should do better than either.
- AIFS + land cover is still broken at Sangley Point (+7.9 C), as in
  iteration 2; the citizen stations do not fix that.
- Port Area (RPM00098425) has no reports in 2024-2026, so it is never scored.

# Citizen bias correction against the official stations (17 Dec 2026, job 231)

Correcting citizen reports by their offset from the official-station analysis
at their point ("nb"), fitted per station, variable and hour on other seasons:

| day 1 HI MAE, 14:00 PHT | official only | bg offset, r1 | raw, r0.5 | nb, r0.5 | **half nb, r0.5** |
|---|---|---|---|---|---|
| IFS ENS mean + land cover | 1.40 | 1.31 | 1.23 | 1.27 | **1.21** |
| IFS ENS control + land cover | 1.42 | 1.31 | 1.23 | 1.27 | **1.21** |
| IFS ENS mean, time only | 1.62 | 1.53 | 1.48 | 1.51 | **1.47** |
| AIFS, time only | 1.71 | 1.66 | **1.55** | 1.64 | 1.59 |

The full offset still over-corrects (the stations' cooler, moister readings are
partly real local climate), so half of it works best. The live map now uses
half the neighbour offset with ratio 0.5 for IFS ENS, and raw reports for the
AIFS fallback. Live offsets (all seasons, all official stations) are in
`citizen_offsets.json`. Tuned-alert CSI barely moves (0.58-0.61).
