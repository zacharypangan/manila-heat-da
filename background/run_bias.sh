#!/usr/bin/env bash
# Stage 2 step 1. Needs stage 1 data (data/stations, data/forecasts).
set -euo pipefail
# Under Slurm the script runs from a spool copy, so prefer the submit dir.
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
.venv/bin/python background/bias_correct.py --data "${HEAT_POC_DATA:-data}" --out background/results
