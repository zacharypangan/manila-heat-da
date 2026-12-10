# Stage 1 results (run 10 Dec 2026 on stl-compute, commit e52b87c)

**AIFS Single beats IFS ENS on heat index at Metro Manila stations, but both run too cool.**
At 14:00 PHT, AIFS heat index MAE is 1.85-2.0 C (bias -1.2 to -1.6 C); IFS ENS control
and mean are 3.1-3.3 C (bias about -3 C). IFS never reached PAGASA's Danger level
(>= 42 C) on any of the 171-176 observed Danger afternoons; AIFS caught 13-20% of them
with a 23-29% false alarm ratio. Dew point is good in both (MAE about 1 C); the error
is mostly air temperature, which a 0.25 deg grid cell mixing sea, bay and city would
explain (a guess, tested in stage 2).

Sample: hot seasons (Mar-May) 2024-2026, 00 UTC runs, 4 GHCNh stations with data:
NAIA (RPI0000RPLL, hourly), Port Area (RPM00098425, 3-hourly, no data 2024-2026),
Science Garden (RPM00098430, 3-hourly), Sangley Point (RPW00041224, 3-hourly).
722 afternoon cases per model and lead day; 2,873 cases at 00/06/12/18 UTC.

## Heat index at 14:00 PHT (06 UTC), same cases

| model | day | n | bias | MAE | RMSE |
|---|---|---|---|---|---|
| aifs-single | 1 | 722 | -1.59 | 2.01 | 2.56 |
| aifs-single | 2 | 722 | -1.26 | 1.85 | 2.44 |
| aifs-single | 3 | 722 | -1.22 | 1.85 | 2.44 |
| ifs-ens-control | 1 | 722 | -2.88 | 3.07 | 3.69 |
| ifs-ens-control | 2 | 722 | -2.85 | 3.08 | 3.74 |
| ifs-ens-control | 3 | 722 | -2.83 | 3.08 | 3.74 |
| ifs-ens-mean | 1 | 722 | -3.10 | 3.26 | 3.85 |
| ifs-ens-mean | 2 | 722 | -3.02 | 3.23 | 3.84 |
| ifs-ens-mean | 3 | 722 | -3.03 | 3.26 | 3.87 |

## All synoptic hours, day 1 (day 2-3 within 0.15 C)

| variable | model | bias | MAE | RMSE |
|---|---|---|---|---|
| t2m | aifs-single | -0.77 | 1.07 | 1.29 |
| t2m | ifs-ens-control | -1.10 | 1.34 | 1.62 |
| t2m | ifs-ens-mean | -1.14 | 1.36 | 1.63 |
| td2m | aifs-single | 0.20 | 0.94 | 1.23 |
| td2m | ifs-ens-control | -0.33 | 0.93 | 1.19 |
| td2m | ifs-ens-mean | -0.34 | 0.91 | 1.17 |
| hi | aifs-single | -1.08 | 1.69 | 2.14 |
| hi | ifs-ens-control | -1.97 | 2.28 | 2.82 |
| hi | ifs-ens-mean | -2.01 | 2.33 | 2.83 |

## PAGASA Danger level (HI >= 42 C) at 14:00 PHT

| model | day | observed | hits | misses | false alarms | POD | FAR |
|---|---|---|---|---|---|---|---|
| aifs-single | 1 | 171 | 23 | 148 | 8 | 0.13 | 0.26 |
| aifs-single | 2 | 173 | 35 | 138 | 14 | 0.20 | 0.29 |
| aifs-single | 3 | 176 | 30 | 146 | 9 | 0.17 | 0.23 |
| ifs-ens-control | 1-3 | 171-176 | 0 | all | 0-1 | 0.00 | - |
| ifs-ens-mean | 1-3 | 171-176 | 0 | all | 0 | 0.00 | - |

IFS ENS by season (2021-2026, day 1 heat index, all hours): MAE 2.2-2.8 C, bias -1.8 to
-2.7 C every year, so the cold bias is stable and learnable. Full tables are in the
CSV files on the server (scorecard/results/*.csv, not committed).

Caveats: 06 UTC values stand in for the daily maximum; 3-hourly stations give fewer
cases than NAIA; AIFS 2024 has 61 runs (archive starts 1 Apr 2024).
