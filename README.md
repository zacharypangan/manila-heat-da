# manila-heat-da

An open-data proof of concept for heat index data assimilation over Metro Manila.
It produces a 1 km heat index analysis and day 1-3 forecast by correcting open
global forecasts (ECMWF IFS and AIFS) with open station and satellite data, and
it will be tested live in the March-May 2027 hot season.

This is an exploratory side project. It is not an official warning service:
PAGASA issues the Philippines' heat index advisories.

## Status

Stage 0, archiving. ECMWF's open-data portal keeps only the last 2-3 days of
forecasts, so a cron job saves the runs we need over the whole Philippines
(4.5-21.5 N, 116-127 E), plus PAGASA's public heat index products. The first
runs (10 Dec 2026) used a Metro Manila box and sit directly under `data/ecmwf/`;
later runs go under `data/ecmwf/ph/`.

| Stage | What | When |
| --- | --- | --- |
| 0 | Archive ECMWF open data and PAGASA heat index products | Dec 2026 onward |
| 1 | Scorecard of raw IFS and AIFS heat index vs stations, 2025-2026 hot seasons | Jan 2027 |
| 2 | Background: bias-corrected, downscaled 1 km temperature and dew point | Jan-Feb 2027 |
| 3 | Analysis: optimal interpolation of stations (then satellite) | Feb 2027 |
| 4 | Live test vs raw IFS, AIFS and PAGASA | Mar-May 2027 |

## Set up the archive job (Linux server)

```bash
git clone https://github.com/zacharypangan/manila-heat-da.git
cd manila-heat-da
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt   # cfgrib needs ecCodes; the eccodes wheel ships it

# Test once by hand: plan first, then a real run
.venv/bin/python archive/archive_ecmwf.py --dry-run
archive/run_daily.sh && tail -n 30 logs/archive_*.log

# Install the cron entry (every 6 hours, catches up missed runs)
archive/install_cron.sh
```

Data goes to `data/` (git-ignored). Set `HEAT_POC_DATA=/some/big/disk` in the
cron line to store it elsewhere. Measured size: about 7.4 MB per day (about
2.7 GB a year) for the whole-Philippines box.

What is saved each day:

| Product | Runs (UTC) | Steps | Variables |
| --- | --- | --- | --- |
| IFS 0.25 deg | 00, 12 | 0-72 h, 3-hourly | 2t, 2d, 10u, 10v, msl, tp, tcc |
| IFS 0.1 deg | 00 | 0-72 h, 3-hourly | same |
| AIFS Single 0.25 deg | 00, 12 | 0-72 h, 6-hourly | same (missing ones skipped) |
| AIFS ENS 0.25 deg, 51 members | 00 | 0-72 h, 6-hourly | 2t, 2d |

Downloads use the AWS mirror by default (the ECMWF portal served only
0.1-1.5 MB/s, so a run took about an hour). Set `ECMWF_SOURCE=ecmwf` (or
`google`, `azure`) in the cron line to switch. Overlapping runs are skipped.

## Data and licences

- ECMWF open data: CC BY 4.0, (c) ECMWF.
- PAGASA heat index products: public web pages, saved for verification only.

## Docs

- Plan: https://claude.ai/artifact/69kb7HxQyX7uMxoJbAJdat
- Where data assimilation fits: https://claude.ai/artifact/G7vhYcBvKb8DGqAM3JXuXW
