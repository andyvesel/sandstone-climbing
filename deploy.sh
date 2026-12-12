#!/usr/bin/env bash
# deploy.sh - build static dossier site into _site/ and keep CHMI data fresh.
#
# Modes (first arg):
#   update        ingest current CHMI data (run hourly)
#   recent        backfill last 7 days of the rolling window (run daily)
#   full          update + recent + export (deploy trigger / manual)
#   publish       full + git commit + push (for automatic scheduled deploy)
#   export        only rebuild static pages from rain.db
#
# Pure Python, no Node/wrangler needed to build.
#
# Schedules (handoff section 10):
#   hourly : ./deploy.sh update
#   daily  : ./deploy.sh recent
#   full   : ./deploy.sh full   (after update, before/for deploy)
#
# Project dir is resolved absolutely so this runs from launchd/cron without a
# login shell PATH. Python resolves to the system interpreter.

set -euo pipefail
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

PYTHON="${PYTHON:-/usr/bin/python3}"
LOG_DIR="$PROJECT_DIR/.deploy"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/$(date +%Y-%m-%d).log"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" | tee -a "$LOG"; }

mode="${1:-full}"
case "$mode" in
  update)
    log "==] update: ingest CHMI"
    "$PYTHON" sandstone_rain.py update | tee -a "$LOG"
    ;;
  recent)
    log "==] recent: rolling 7-day window"
    "$PYTHON" sandstone_rain.py recent --days 7 | tee -a "$LOG"
    ;;
  export)
    log "==] export: build static pages"
    "$PYTHON" export_pages.py | tee -a "$LOG"
    ;;
  full)
    log "==] full pipeline"
    "$PYTHON" sandstone_rain.py update | tee -a "$LOG"
    "$PYTHON" sandstone_rain.py recent --days 7 | tee -a "$LOG"
    "$PYTHON" export_pages.py | tee -a "$LOG"
    log "==] done. _site pages: $(ls _site/*.html | wc -l | tr -d ' ')"
    ;;
  publish)
    log "==] publish: full + git push"
    "$PYTHON" sandstone_rain.py update | tee -a "$LOG"
    "$PYTHON" sandstone_rain.py recent --days 7 | tee -a "$LOG"
    "$PYTHON" export_pages.py | tee -a "$LOG"
    log "==] done. _site pages: $(ls _site/*.html | wc -l | tr -d ' ')"

    # Commit fresh build and push so Cloudflare Pages redeploys.
    git add -A
    if git diff --cached --quiet; then
      log "no changes to commit (data unchanged)"
    else
      git commit -m "chore: refresh CHMI conditions $(date +%Y-%m-%d)" \
        >>"$LOG" 2>&1
      git push >>"$LOG" 2>&1
      log "pushed to origin/main"
    fi
    ;;
  *)
    echo "usage: $0 {update|recent|export|full|publish}" >&2
    exit 2
    ;;
esac
log "==] ok"