#!/usr/bin/env bash
# install-schedule.sh - install the launchd schedules for sandstone rain.
#
# Loads two LaunchAgents:
#   com.sandstonerain.update  - ingest + publish CHMI data (twice daily 07:00/19:00)
#   com.sandstonerain.recent  - backfill rolling 7-day window (daily 04:40)
#
# Each job calls deploy.sh with an absolute path, so no login shell PATH is
# needed. Logs go to the project .deploy/ directory.
#
# Uninstall (remove both jobs):
#   launchctl unload ~/Library/LaunchAgents/com.sandstonerain.update.plist
#   launchctl unload ~/Library/LaunchAgents/com.sandstonerain.recent.plist
#   rm ~/Library/LaunchAgents/com.sandstonerain.*.plist

set -euo pipefail
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LA="$HOME/Library/LaunchAgents"
mkdir -p "$LA"

for job in com.sandstonerain.update com.sandstonerain.recent; do
  dst="$LA/$job.plist"
  cp "$PROJECT_DIR/infra/$job.plist" "$dst"
  # sanity references: absolute path inside the copied plist
  if ! grep -q "$PROJECT_DIR/deploy.sh" "$dst"; then
    echo "! $dst does not reference $PROJECT_DIR/deploy.sh; aborting" >&2
    exit 1
  fi
  launchctl unload "$dst" >/dev/null 2>&1 || true
  launchctl load "$dst"
  echo "loaded: $dst"
done

echo "Schedules installed. Check: launchctl list | grep sandstonerain"