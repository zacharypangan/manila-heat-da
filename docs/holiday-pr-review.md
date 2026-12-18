# Review notes on the open pull requests (holiday run)

Written by an unattended upkeep run on 2026-12-19 against `main` at `d1edbbf`.
Nothing here was posted on the PRs; these are notes for the next human review.

## State of the PRs on 2026-12-19

| PR | Branch | State | Merges cleanly into current `main`? |
|---|---|---|---|
| #1 Typhoon scorecard | `claude/project-thread-aa6wrl` (`fcfbfee`) | open | No: conflict in `requirements.txt` |
| #2 Sangley Point SYNOPs | `live/sangley-synop` (`3558a83`) | open | No: conflict in `live/run_live.py` (2 hunks) |
| #3 Citizen weather stations | `claude/project-thread-eu77oi` | **already merged** (2026-12-17), followed by #4 (live citizen stations, merged 2026-12-17) | n/a |

The task brief listed #3 as open; it was merged before this run. Its review
notes below are therefore post-merge notes on `main`.

Both open PRs branched before #3/#4 landed (#1 from `b64ba67`, #2 from
`828b2be`, 11 commits behind `main`), which is the cause of both conflicts.

## Merge order

Recommended: **#1 first, then #2 (rebased).**

- #1 touches `live/` not at all; its only conflict is `requirements.txt`
  (main added `lxml>=5.0` at the end, #1 adds `s3fs`, `h5netcdf`, `h5py` at
  the end). Resolution: keep all four lines.
- #1 and #2 both edit the README stage table (#2 rewrites the stage 4 row, #1
  adds a row T after it and edits the "Results so far" line). Each merges into
  `main` alone, but a test merge of #2 on top of #1 conflicts in `README.md`.
  Trivial to resolve by hand.
- #2 needs a real rebase, not a mechanical conflict fix (see below).

## PR #2: Sangley Point SYNOPs from OGIMET

The parser (`parse_synop`) is careful and well tested (calm-wind `10000`
groups, `00fff`, section 3 extremes, `29UUU`, NIL). The problems are all about
the code it was written against.

1. **Rebase conflicts with the citizen-station analysis loop (#4).** On `main`
   the analysis loop now builds `frames` from `(metars, OI ratio)` and
   `(cit, CITIZEN_RATIO)`, takes the report *closest to the hour* per station,
   skips valid times more than 30 min in the future, and runs a separate OI
   per variable with per-observation ratios. #2's `reports_near()` takes the
   *latest* report within +-30 min and orders METAR before SYNOP, and replaces
   `metars` with a combined `obs` frame. When rebasing, the SYNOPs should join
   as a third source in main's loop (with the official ratio), and the
   METAR-before-SYNOP preference should be applied per station after the
   closest-to-hour pick. `reports_near()` and `test_metar_first_then_synop`
   will need to change with it.
2. **Docstring conflict.** Main's module docstring step 3 now describes citizen
   reports; #2 rewrites the same lines. Keep both texts.
3. **Behaviour to check after the rebase:** a SYNOP and a citizen station can
   now both be near Sangley, and the SYNOP gets the official ratio (0.25)
   while citizens get 0.5. That is the intended weighting, but it has not been
   tested in the held-out evaluation, which used GHCNh's Sangley series (the
   same SYNOPs, so the background is consistent).
4. **Missing test:** `fetch_synops` when the request raises
   (`requests.RequestException`) should return an empty frame and the run
   should continue on METARs. Easy to add with the same monkeypatch pattern.
5. **Minor:** `fetch_synops` sends a fixed `User-Agent: heat-poc/0.1`; OGIMET
   asks for moderate request rates. The live job runs a few times a day, so
   this is fine, but a comment on the expected call rate would help.

## PR #1: Typhoon scorecard

Large, self-contained (`typhoon/`), with tracker tests on synthetic lows.

1. **Rain rerun will crash on the committed fields.** `typhoon/results/README.md`
   says the scored run fetched fields with `TYPHOON_RAIN=0`. With that setting
   `fetch_fields.py` writes no `tp` variable, and `rain.py` does
   `xr.open_dataset(f).tp` with no check, so it raises `AttributeError`.
   Either the rain run used a separate fetch with `TYPHOON_RAIN=1` (then say so
   in the README), or the August-November rerun must refetch IFS, AIFS and
   GraphCast with rain on. Note that `fetch_one` returns "cached" for any file
   that exists, so rerunning with `TYPHOON_RAIN=1` into the same folder changes
   nothing; it needs a new `--out` folder. Suggest a clear error message in
   `rain.py` when `tp` is missing.
2. **Partial CMORPH months are silent.** When a CMORPH day returns 404,
   `obs_day` logs a warning and the case is skipped; the summary is still
   written. A rerun made while NCEI has published only part of a month would
   look complete. Suggest logging the count of skipped days at the end (or
   failing when any day inside the storm period is missing).
3. **Case count wording.** The README table says 38 day-1 cases down to 19 on
   day 5; the project notes elsewhere quote "414 cases" for July. These are
   probably cases x models x days, but the README should state the unit.
4. **GraphCast unit check is a heuristic.** `fetch_mlwp` converts `apcp` from
   metres when its maximum is below 5. Fine for typhoon boxes, but a units
   attribute check would be safer.
5. **Tracker `_refine`:** the second-axis update reads
   `val = min(val, val - 0.25*(a-c)*dj + 0.0)`. It is correct (it adds the two
   1-D corrections) but reads like a typo for `b - ...`; a comment or
   rewriting it as `val -= 0.125*(a-c)**2/den` (clipped) would avoid a future
   "fix" that breaks it.
6. **Missing tests:** no test for `rain.py` scoring (a 2x2 synthetic case
   would pin the CSI and bias arithmetic), and none for `besttrack.is_active`.
7. **README "Data and licences":** the new bullet is followed by a blank line
   before the existing bullets, which splits the list in two when rendered.
8. **Repo size:** `errors.csv.gz` (730 kB) and `track_intensity.png` (160 kB)
   are committed. Fine for now; worth deciding whether results binaries
   belong in git long term.

## PR #3 (merged): citizen stations, post-merge notes

1. `obs/archive_obs.py`, `load_citizens`, `madis_id` and `correct_citizens`
   are covered by `tests/test_obs.py`. The netCDF test
   (`test_madis_read_box`) is skipped when `netCDF4` is not installed; it is in
   `requirements.txt`, so a full install runs it (it passed in this run).
2. `correct_citizens` computes offsets even in `raw` mode and then discards
   them. Harmless; noted only because the `nb`/`nb50` "drop if no offset"
   rule is implicit (NaN offset makes the corrected value NaN). A one-line
   comment would make that rule easier to see.
3. The held-out tests show citizen stations help with OI. No committed run
   combines citizen stations with the EnKF variants (see
   `docs/enkf-vs-oi-decision.md`).
