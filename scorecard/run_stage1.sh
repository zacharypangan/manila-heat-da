#!/usr/bin/env bash
# Stage 1: download station obs and past forecasts, then score them.
set -euo pipefail
# Under Slurm the script runs from a spool copy, so prefer the submit dir.
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
PY=.venv/bin/python
DATA="${HEAT_POC_DATA:-data}"
$PY scorecard/fetch_stations.py --years 2021 2026 --out "$DATA/stations"
$PY scorecard/fetch_forecasts.py --stations "$DATA/stations/stations.csv" \
    --seasons 2021 2022 2023 2024 2025 2026 --out "$DATA/forecasts"
$PY scorecard/score.py --data "$DATA" --out scorecard/results
