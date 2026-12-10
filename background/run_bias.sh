#!/usr/bin/env bash
# Stage 2 step 1. Needs stage 1 data (data/stations, data/forecasts).
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python background/bias_correct.py --data "${HEAT_POC_DATA:-data}" --out background/results
