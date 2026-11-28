#!/usr/bin/env bash
# Turn the publisher on (or off with --off). It runs every 10 minutes while the Mac is awake.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
LABEL=com.badwithoutreason.ig-publisher
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"
if [ "${1:-}" = "--off" ]; then
  launchctl bootout "gui/$(id -u)" "$DEST" 2>/dev/null || true
  rm -f "$DEST"; echo "Publisher off."; exit 0
fi
mkdir -p "$HOME/Library/LaunchAgents"
sed "s|REPO_PATH|$REPO|g" "$REPO/scheduler/$LABEL.plist" > "$DEST"
launchctl bootout "gui/$(id -u)" "$DEST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$DEST"
echo "Publisher on: every 10 minutes. Log: $REPO/scheduler/publisher.log"
