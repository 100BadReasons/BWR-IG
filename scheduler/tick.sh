#!/usr/bin/env bash
# Run by launchd every 10 minutes: post what's approved and due, then save live stories' numbers
# (at most once an hour; Instagram drops story insights 24 h after a story goes up).
cd "$(dirname "$0")/.."
./ig.sh publish-due
./ig.sh stories --min-interval 3600 || true
