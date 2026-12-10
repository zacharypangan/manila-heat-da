#!/usr/bin/env bash
# Install (or update) the cron entry. Safe to run more than once.
# Runs every 6 hours. Each run fetches today's and yesterday's forecast runs
# that are published and not yet saved, so a missed slot or a late product is
# caught up on the next run. Independent of the server's time zone.
set -euo pipefail
SCRIPT="$(cd "$(dirname "$0")" && pwd)/run_daily.sh"
chmod +x "${SCRIPT}"
LINE="17 */6 * * * ${SCRIPT}  # heat-poc-archive"
( crontab -l 2>/dev/null | grep -v 'heat-poc-archive' || true ; echo "${LINE}" ) | crontab -
echo "Installed:"; crontab -l | grep heat-poc-archive
