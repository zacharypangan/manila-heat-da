#!/usr/bin/env bash
# Cron wrapper for the live map (name kept so the crontab line stays the same).
# Runs all year since Dec 2026 (was Feb-Jun only). Tries the best setup first,
# IFS ENS mean + land cover + OI; if no IFS ENS run is archived yet, falls back
# to AIFS Single + time correction + OI. Logs to logs/live_YYYYMM.log.
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "${REPO}/logs"
exec 9>"${REPO}/logs/.live.lock"
flock -n 9 || exit 0
LOG="${REPO}/logs/live_$(date -u +%Y%m).log"
cd "${REPO}"
PRODUCT=ifs-ens PLACE=covariates live/run_live.sh >> "$LOG" 2>&1 && exit 0
echo "$(date -u +%FT%TZ) ifs-ens failed, falling back to aifs-single" >> "$LOG"
PRODUCT=aifs-single PLACE=none live/run_live.sh >> "$LOG" 2>&1
