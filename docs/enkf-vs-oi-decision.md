# Decision memo: replace OI with the rescaled EnKF (AIFS ENS spread)?

Draft, 2026-12-19. Sources: `analysis/results/README.md` on `main` (jobs 223,
227, 230, 231) and the project notes. Statements not backed by a committed
result are marked **[inference]** or **[not in repo]**.

## The decision

Whether the live map (`live/run_live.py`) should switch its analysis step from
optimal interpolation (OI, L = 20 km, ratio 0.25, citizen ratio 0.5) to the
ensemble variant with member spread rescaled to the station error, using AIFS
ENS members, before the March-May 2027 hot season.

## What the committed results show

All numbers: day-1 heat index at 14:00 PHT, each official station held out in
turn, IFS ENS mean + land cover background unless noted.

| Result | OI | Rescaled EnKF | Source |
|---|---|---|---|
| 2024-26, IFS ENS members | MAE 1.40, CSI 0.44 | **MAE 1.36, CSI 0.48** | job 227 |
| 2026 only, IFS ENS members | 1.40, 0.47 | 1.42, 0.51 | job 227 |
| 2026 only, AIFS ENS members | 1.40, 0.47 | 1.44, 0.46 | job 227 |
| OI + citizen stations (half neighbour offset) | **1.21** | not tested | job 231 |

- The rescaled EnKF is the only ensemble variant to beat OI over three
  seasons, with the same setting chosen in every season (lambda 2,
  univariate). The README calls the gain (0.04 C MAE) "small and within what
  3 stations can resolve".
- With AIFS ENS members, the committed test covers **one season (2026)** and
  the rescaled EnKF is **worse** than OI on MAE (1.44 vs 1.40). AIFS ENS
  exists only from July 2025 (`analysis/run_enkf.sh`), so only the 2026 hot
  season can be tested with it.
- Adding the citizen stations to OI cut MAE from 1.40 to 1.21: about five
  times the EnKF's best gain. No committed run combines citizen stations with
  any EnKF variant.
- The recorded decision (job 227) was: "OI stays live. Revisit the rescaled
  EnKF once more stations are added; it is the candidate to put live."

## What is reported but not committed

- **[not in repo]** A multi-season test in which the rescaled EnKF with AIFS
  ENS spread edged out OI. The results, the job number and the commit are on
  the workstation. Since AIFS ENS covers only one hot season, "multi-season"
  must mean something other than the hot-season test above (for example a
  year-round test, or AIFS ENS spread rescaling IFS members)
  **[inference]**. This needs to be written up before it can carry the
  decision.
- **[not in repo]** A held-out test in which citizen stations lower heat
  index MAE in all models. This agrees with the committed job 230/231 tables,
  which cover AIFS and IFS ENS.

## Questions to settle

1. **Is the new AIFS result on the same cases and the same scoring** as
   jobs 227 and 231 (official stations held out, settings chosen out of
   sample, 14:00 PHT day 1)? If it uses different seasons or hours, it cannot
   be compared with the 1.21 C OI + citizen number.
2. **Does the EnKF gain survive the citizen stations?** With 9 stations
   instead of 3, OI's exp(-r/20 km) covariance may already capture most of
   what the ensemble adds; or the ensemble may gain more, as job 223
   expected. Needed: rescaled EnKF + citizen stations vs OI + citizen
   stations, same cases.
3. **Is the gain larger than the noise?** A paired bootstrap of the per-case
   differences (as the typhoon scorecard does for its skill tables) would say
   whether 0.04 C is distinguishable from zero.
4. **Danger-day skill.** OI + land cover had the best tuned CSI (0.55); job
   223 found the ensemble raises false alarms. Any switch should report POD,
   FAR and tuned CSI, not only MAE.
5. **Operational cost [inference].** The live job would need AIFS ENS members
   for each run (51 members of 2t and 2d are already archived, per the README
   table), plus a fallback to OI when they are late or missing. The archive
   already saves them, so the extra cost is mainly code and run time.

## Options

| Option | For | Against |
|---|---|---|
| A. Keep OI live (status quo) | Best committed result (with citizens 1.21); simple; tested live | Leaves a possible small gain unused |
| B. Switch to rescaled EnKF (AIFS ENS) | Uses flow-dependent patterns; reported multi-season edge **[not in repo]** | Committed AIFS result is worse than OI; untested with citizen stations; new failure modes in the live job |
| C. Run EnKF in shadow mode next to OI through March-May 2027 | Real-time comparison on new data at low risk | More code in the live job; one more map to check |

**Suggested reading of the evidence [inference]:** the committed results
support option A or C, not B. Option B becomes reasonable if questions 1-3
come back positive and the new result is committed with its job and commit
number.
