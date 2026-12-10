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
