#!/usr/bin/env bash
# Run by launchd every 10 minutes: post what's approved and due, then save live stories' numbers
# (at most once an hour; Instagram drops story insights 24 h after a story goes up).
#
# If publishing fails, say so: a dated line in publisher.log, a macOS notification (at most once an
# hour, so a lasting problem doesn't ping every 10 minutes) and a non-zero exit that launchctl shows.
cd "$(dirname "$0")/.."
stamp() { date -u +%Y-%m-%dT%H:%M:%SZ; }

./ig.sh publish-due
status=$?
./ig.sh stories --min-interval 3600 || true

if [ "$status" -ne 0 ]; then
  echo "$(stamp) publish-due FAILED (exit $status). Posts due now won't go out until this is fixed."
  last=scheduler/.last_alert
  if [ ! -f "$last" ] || [ -n "$(find "$last" -mmin +59 2>/dev/null)" ]; then
    touch "$last"
    /usr/bin/osascript -e 'display notification "Scheduled posts are not going out. See scheduler/publisher.log in ~/Code/BWR-IG." with title "Instagram publisher failed" sound name "Basso"' 2>/dev/null || true
  fi
fi
exit "$status"
