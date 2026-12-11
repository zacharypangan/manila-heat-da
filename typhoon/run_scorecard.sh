#!/usr/bin/env bash
# Typhoon scorecard: best tracks -> model fields -> tracker -> scores.
# Under Slurm: sbatch -p cpu -D . -c 8 --mem 32G typhoon/run_scorecard.sh
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
PY=.venv/bin/python
DATA="${HEAT_POC_DATA:-data}/typhoon"
SEASONS="${TYPHOON_SEASONS:-2026}"
$PY typhoon/besttrack.py --seasons $SEASONS --out "$DATA"
$PY typhoon/fetch_fields.py --inits "$DATA/inits.txt" --out "$DATA/fields" --workers "${SLURM_CPUS_PER_TASK:-6}"
$PY typhoon/ecmwf_tracks.py --data "$DATA" || echo "ECMWF track files failed, scoring without them"
$PY typhoon/score.py --data "$DATA" --out typhoon/results --retrack
$PY typhoon/rain.py --data "$DATA" --out typhoon/results || echo "rain scoring failed, see log"
