# Holiday upkeep log

Unattended weekly runs on branch `claude/holiday-upkeep`, 2026-12-18 to
2027-01-08. Each entry: what was done, what is next, open questions.

## 2026-12-19 (run 1)

**CMORPH check: could not be done.** The run's network policy blocks
`www.ncei.noaa.gov` (proxy answered HTTP 403 "host not allowed"). URLs tried:

- https://www.ncei.noaa.gov/data/cmorph-high-resolution-global-precipitation-estimates/access/daily/0.25deg/2026/
- https://www.ncei.noaa.gov/data/cmorph-high-resolution-global-precipitation-estimates/access/hourly/0.25deg/2026/
- https://www.ncei.noaa.gov/data/cmorph-high-resolution-global-precipitation-estimates/access/30min/8km/2026/

Status of August-November 2026 CMORPH: **unknown**. Last known (PR #1
README, 16 Dec): daily data stops at July 2026. To let later runs check,
`www.ncei.noaa.gov` must be added to the allowed hosts of the cloud
environment these runs use.

Steps to rerun the rain scores once August-November is published (on the
workstation; nothing was downloaded here):

```bash
cd manila-heat-da
git fetch origin && git checkout claude/project-thread-aa6wrl   # PR #1; rain.py is not on main yet
DATA="${HEAT_POC_DATA:-data}/typhoon"
# 1. Check the month folders exist (e.g. .../daily/0.25deg/2026/11/ lists 30 files).
# 2. The scored run fetched fields with TYPHOON_RAIN=0, which writes no tp,
#    and rain.py needs tp. If $DATA/fields/ifs/*.nc have no tp variable,
#    refetch the three rain models with rain on (only needs 00 UTC starts):
python -c "import xarray as xr,glob; print('tp' in xr.open_dataset(sorted(glob.glob('$DATA/fields/ifs/*00.nc'))[-1]))"
#    fetch_fields.py skips files that already exist, so write to a new folder
#    and point rain.py at it (rain.py reads <data>/besttrack.parquet and
#    <data>/fields/<model>/YYYYmmdd00.nc):
RDATA="$DATA/rain_run"; mkdir -p "$RDATA"
ln -sf "$(realpath "$DATA/besttrack.parquet")" "$RDATA/besttrack.parquet"
TYPHOON_RAIN=1 TYPHOON_MAX_LEAD=120 .venv/bin/python typhoon/fetch_fields.py \
    --inits "$DATA/inits.txt" --out "$RDATA/fields" --models ifs aifs graphcast --workers 8
#    (if tp is already there, use RDATA="$DATA" and skip the fetch)
# 3. Rerun the rain scores (CMORPH days are cached in $RDATA/cmorph/):
.venv/bin/python typhoon/rain.py --data "$RDATA" --out typhoon/results
# 4. grep the log for "CMORPH ... HTTP 404": any hit means a day was skipped.
# 5. Update the rain section of typhoon/results/README.md (storms, case counts).
```

**Review notes:** `docs/holiday-pr-review.md`. Main findings: PR #3 was
already merged (with #4) on 17 Dec; #1 and #2 both conflict with current
`main` (#1 trivially in `requirements.txt`, #2 substantially in
`live/run_live.py` because #4 rewrote the analysis loop). Suggested order:
#1, then a rebased #2. #1's `rain.py` will fail on fields fetched with
`TYPHOON_RAIN=0`.

**Decision memo:** `docs/enkf-vs-oi-decision.md`. Committed results favour
keeping OI (with citizen stations, 1.21 C) or running the EnKF in shadow; the
AIFS ENS multi-season result is not in the repo.

**Upkeep:** added `tests/test_model_helpers.py` (per-observation OI ratios as
used by the live citizen stations, Td capped at T in `analyse`,
`add_time_features`). No change to live code. Test suite: 16 passed (with
`netCDF4` installed; without it, one test is skipped).

**Next:** retry the CMORPH check if the host is allowed; otherwise there is
little left for unattended runs beyond keeping the review notes current if
the PR branches move.

**Open questions:**

- Should `www.ncei.noaa.gov` be added to the environment's allowed hosts so
  the weekly runs can do the CMORPH check?
- Where is the multi-season AIFS ENS EnKF result (job, commit)? It is the
  main input the decision memo lacks.
- Did the PR #1 rain run use separately fetched fields with `tp`?

## 2026-12-23 (run 2)

**CMORPH check: still could not be done.** `www.ncei.noaa.gov` is still
blocked by the run's network policy (HTTPS proxy: HTTP 403 "host not
allowed"; the web fetcher could not resolve the host either). URLs tried:

- https://www.ncei.noaa.gov/data/cmorph-high-resolution-global-precipitation-estimates/access/daily/0.25deg/2026/
- https://www.ncei.noaa.gov/data/cmorph-high-resolution-global-precipitation-estimates/access/hourly/0.25deg/2026/

Status of August-November 2026 CMORPH: **unknown**. The rerun steps in the
run 1 entry still apply.

**Review notes:** no update needed. The PR heads have not moved since run 1
(#1 `fcfbfee`, #2 `3558a83`; #3 and #4 merged on 17 Dec).

**Decision memo:** no change; no new results committed to `main`.

**Upkeep:** added `tests/test_aprs_helpers.py`: APRS day-of-month
resolution across a year boundary, past a short month and with a few
minutes of clock skew; `dewpoint_c` as the inverse of `relative_humidity`;
NaN for invalid inputs. No change to live code. Test suite: 25 passed
(after `pip install -r requirements.txt pytest`; a fresh container lacks
`scikit-learn` and the suite fails at collection without it).

**Next:** retry the CMORPH check if the host becomes allowed. Without it,
the remaining runs have little to do beyond checking whether the PR branches
moved.

**Open questions:** as in run 1. The main blocker is still the network policy
for `www.ncei.noaa.gov`.

## 2026-12-26 (run 3)

CMORPH check still blocked (`www.ncei.noaa.gov` denied by network policy: proxy HTTP 403 on .../access/daily/0.25deg/2026/, web fetcher cannot resolve the host); PR heads unchanged (#1 `fcfbfee`, #2 `3558a83`), `main` unchanged (`d1edbbf`), so no review or memo update; test suite 25 passed; nothing else useful to add.

## 2026-12-30 (run 4)

CMORPH check still blocked (`www.ncei.noaa.gov` denied by network policy: proxy HTTP 403 on .../access/daily/0.25deg/2026/, web fetcher cannot resolve the host); PR heads unchanged (#1 `fcfbfee`, #2 `3558a83`), `main` unchanged (`d1edbbf`), so no review or memo update; test suite 25 passed; nothing else useful to add.

## 2027-01-02 (run 5)

CMORPH check still blocked (`www.ncei.noaa.gov` denied by network policy: proxy HTTP 403 on .../access/daily/0.25deg/2026/; the CPC mirror hosts `ftp.cpc.ncep.noaa.gov` and `www.cpc.ncep.noaa.gov` are denied too); PR heads unchanged (#1 `fcfbfee`, #2 `3558a83`), `main` unchanged (`d1edbbf`), so no review or memo update; test suite 25 passed; nothing else useful to add.
