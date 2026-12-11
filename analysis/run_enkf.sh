#!/usr/bin/env bash
# Stage 5: ensemble (EnKF-style) assimilation vs OI. Submit with:
#   sbatch -p cpu -c 8 --mem 32G -o logs/enkf_%j.out analysis/run_enkf.sh
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
DATA="${HEAT_POC_DATA:-data}"
.venv/bin/python analysis/evaluate_enkf.py --data "$DATA" --out analysis/results
