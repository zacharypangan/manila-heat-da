#!/usr/bin/env bash
# Stage 4: live maps from the latest archived run + live METARs.
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
DATA="${HEAT_POC_DATA:-data}"
.venv/bin/python live/run_live.py --data "$DATA" --product "${PRODUCT:-aifs-single}" --place "${PLACE:-none}" --out "$DATA/live"
