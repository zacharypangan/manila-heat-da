#!/usr/bin/env bash
# Stages 2-3: build 1 km covariates (once), then evaluate background + OI.
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
DATA="${HEAT_POC_DATA:-data}"
if [ ! -f "$DATA/static/covariates.nc" ]; then
  .venv/bin/python background/build_static.py --out "$DATA/static/covariates.nc"
elif ! .venv/bin/python -c "import sys, xarray as x; sys.exit(0 if 'lst_anom' in x.open_dataset('$DATA/static/covariates.nc') else 1)"; then
  .venv/bin/python background/build_static.py --lst-only --out "$DATA/static/covariates.nc"
fi
.venv/bin/python analysis/evaluate.py --data "$DATA" --out analysis/results
