#!/usr/bin/env bash
# Install (or update) the live-map cron entry. Safe to run more than once.
# Runs every 3 hours; run_live_season.sh exits at once outside February-June.
set -euo pipefail
SCRIPT="$(cd "$(dirname "$0")" && pwd)/run_live_season.sh"
chmod +x "${SCRIPT}"
LINE="45 */3 * * * ${SCRIPT}  # heat-poc-live"
( crontab -l 2>/dev/null | grep -v 'heat-poc-live' || true ; echo "${LINE}" ) | crontab -
echo "Installed:"; crontab -l | grep heat-poc-live
