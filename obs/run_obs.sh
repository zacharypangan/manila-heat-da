#!/usr/bin/env bash
# Hourly forward archive of live CWOP and PAGASA AWS reports (obs/archive_obs.py).
# Suggested cron line (not installed automatically):
#   7 * * * * /path/to/manila-heat-da/obs/run_obs.sh
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DATA="${HEAT_POC_DATA:-${REPO}/data}"
mkdir -p "${REPO}/logs"
"${REPO}/.venv/bin/python" "${REPO}/obs/archive_obs.py" --out "${DATA}/obs_live" \
  >> "${REPO}/logs/obs_$(date -u +%Y%m).log" 2>&1
