#!/usr/bin/env bash
# Stage 5: ensemble (EnKF-style) assimilation vs OI. Submit with:
#   sbatch -p cpu -c 8 --mem 32G -o logs/enkf_%j.out analysis/run_enkf.sh
# 1) IFS ENS covariances, all seasons (with cycling test)
# 2) IFS ENS covariances, 2026 only, and 3) AIFS ENS covariances, 2026 only
#    (AIFS ENS exists only from July 2025): the same cases, so 2 vs 3 is fair.
set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
DATA="${HEAT_POC_DATA:-data}"
PY=.venv/bin/python
$PY analysis/evaluate_enkf.py --data "$DATA" --out analysis/results
$PY analysis/evaluate_enkf.py --data "$DATA" --out analysis/results --members ifs --seasons 2026 --tag _ifs2026 --skip-cycling
$PY analysis/evaluate_enkf.py --data "$DATA" --out analysis/results --members aifs --seasons 2026 --tag _aifs2026 --skip-cycling
