# Stage 2 step 1 results (run 10 Dec 2026 on stl-compute, Slurm job 213, commit 964c34a)

**A simple correction removes most of the cold bias at stations it has seen,
but it does not transfer between stations.** Heat index at 14:00 PHT, day 1,
2024-2026 hot seasons, 722 cases per row, same cases as stage 1.

## New season, known stations (train on other seasons)

| model | method | HI bias | HI MAE | Danger POD | Danger FAR |
|---|---|---|---|---|---|
| aifs-single | raw | -1.59 | 2.01 | 0.13 | 0.26 |
| aifs-single | hourly | -0.06 | 1.49 | 0.50 | 0.36 |
| aifs-single | gbm | 0.05 | 1.57 | 0.48 | 0.29 |
| ifs-ens-control | raw | -2.88 | 3.07 | 0.00 | - |
| ifs-ens-control | gbm | -0.35 | 1.53 | 0.44 | 0.21 |
| ifs-ens-mean | raw | -3.10 | 3.26 | 0.00 | - |
| ifs-ens-mean | gbm | -0.38 | 1.50 | 0.48 | 0.24 |

Heat index error drops by a quarter for AIFS and by half for IFS, and Danger
hits go from 0-13% to about 45-50%. The simple hour-of-day correction is as
good as gradient boosting.

## New station (train on the other stations)

Held-out station results, AIFS + gbm, all lead days:

| station | raw HI bias | corrected HI bias | corrected HI MAE |
|---|---|---|---|
| NAIA | -1.18 | 0.14 | 1.13 |
| Science Garden (inland) | 0.00 | +1.70 | 1.87 |
| Sangley Point (coast) | -2.90 | -2.24 | 2.40 |

The stations need different corrections: the model is about 3 C too cool at
coastal Sangley Point and about right at inland Science Garden. A correction
learned elsewhere overshoots one and undershoots the other. So a 1 km map
cannot be one city-wide correction: it needs place-specific inputs (land cover,
distance to the coast, satellite surface temperature) in step 2, and the
hourly assimilation of live station readings in stage 3. Port Area had no
afternoon cases.

Full tables: background/results/bias_results.md on the server (not committed).
