#!/usr/bin/env bash
# Cron wrapper: live maps only in the hot season (Feb-Jun), logs to logs/live_YYYYMM.log.
set -uo pipefail
MONTH=$(date -u +%-m)
[ "$MONTH" -ge 2 ] && [ "$MONTH" -le 6 ] || exit 0
REPO="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "${REPO}/logs"
exec 9>"${REPO}/logs/.live.lock"
flock -n 9 || exit 0
cd "${REPO}" && PRODUCT="${PRODUCT:-aifs-single}" live/run_live.sh >> "${REPO}/logs/live_$(date -u +%Y%m).log" 2>&1
