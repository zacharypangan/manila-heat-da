#!/usr/bin/env bash
# Stages 2-3: build 1 km covariates (once), then evaluate background + OI.
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
DATA="${HEAT_POC_DATA:-data}"
[ -f "$DATA/static/covariates.nc" ] || .venv/bin/python background/build_static.py --out "$DATA/static/covariates.nc"
.venv/bin/python analysis/evaluate.py --data "$DATA" --out analysis/results
