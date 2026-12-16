#!/usr/bin/env bash
# Citizen stations in the OI: forecasts at the MADIS points (once), then the held-out test.
# Run from the repo root under Slurm: sbatch -p cpu -D . analysis/run_extra.sh
# MAIN_DATA: data folder holding stations/, forecasts/, static/ (default: data).
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
MAIN_DATA="${MAIN_DATA:-data}"
.venv/bin/python scorecard/fetch_forecasts.py --stations data/stations_madis/stations.csv \
  --seasons 2024 2025 2026 --out data/forecasts_madis
.venv/bin/python analysis/evaluate_extra.py --data "$MAIN_DATA" --extra data/stations_madis \
  --extra-forecasts data/forecasts_madis --out analysis/results
