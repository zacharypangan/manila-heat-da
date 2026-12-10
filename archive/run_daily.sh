#!/usr/bin/env bash
# Archive job (every 6 h via cron): ECMWF open-data forecasts + PAGASA heat index products.
# Run by cron (see install_cron.sh). Logs go to ../logs/archive_YYYYMM.log
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PY="${REPO}/.venv/bin/python"
DATA="${HEAT_POC_DATA:-${REPO}/data}"
LOG_DIR="${REPO}/logs"
mkdir -p "${LOG_DIR}"
LOG="${LOG_DIR}/archive_$(date -u +%Y%m).log"
# Skip this run if the previous one is still going.
exec 9>"${LOG_DIR}/.archive.lock"
flock -n 9 || { echo "$(date -u +%FT%TZ) previous run still active, skipping" >> "${LOG}"; exit 0; }
{
  echo "=== $(date -u +%FT%TZ) start"
  "${PY}" "${REPO}/archive/archive_ecmwf.py" --source "${ECMWF_SOURCE:-aws}" --out "${DATA}/ecmwf"; ec1=$?
  "${PY}" "${REPO}/archive/archive_pagasa.py" --out "${DATA}/pagasa"; ec2=$?
  echo "=== $(date -u +%FT%TZ) end ecmwf=${ec1} pagasa=${ec2}"
} >> "${LOG}" 2>&1
