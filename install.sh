#!/usr/bin/env bash
# Links the BWR-IG agents and manager skill into Brand DNA/.claude, and copies the starter
# workspace into IG/Manager without overwriting anything already there. Safe to re-run.
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
BWR="$HOME/Library/Mobile Documents/com~apple~CloudDocs/Desktop/Bad Without Reason"
BRAND="$BWR/Brand DNA"
MGR="$BWR/IG/Manager"

[ -d "$BRAND/.claude" ] || { echo "Can't find $BRAND/.claude"; exit 1; }
mkdir -p "$BRAND/.claude/agents" "$BRAND/.claude/skills" "$MGR"

for f in "$REPO"/agents/*.md; do
  ln -sfn "$f" "$BRAND/.claude/agents/$(basename "$f")"
  echo "agent  $(basename "$f")"
done
for d in "$REPO"/skills/*/; do
  name="$(basename "$d")"
  ln -sfn "${d%/}" "$BRAND/.claude/skills/$name"
  echo "skill  $name"
done

# -n: never overwrite the manager's live files
cp -Rn "$REPO/workspace/." "$MGR/" || true   # macOS cp -n exits 1 when it skips existing files
echo "workspace -> $MGR"
