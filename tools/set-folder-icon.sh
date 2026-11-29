#!/usr/bin/env bash
# Give a Finder folder a custom icon (macOS). Usage: tools/set-folder-icon.sh <image.png> <folder>
# Undo: Finder > Get Info on the folder, click the small icon at the top left, press Delete.
set -euo pipefail
img="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
dir="$2"
[ -f "$img" ] || { echo "No image at $img"; exit 1; }
[ -d "$dir" ] || { echo "No folder at $dir"; exit 1; }
/usr/bin/osascript -l JavaScript - "$img" "$dir" <<'JS'
ObjC.import('AppKit');
function run(argv) {
  const image = $.NSImage.alloc.initWithContentsOfFile(argv[0]);
  if (!image || image.isNil()) throw new Error('Could not read ' + argv[0]);
  const ok = $.NSWorkspace.sharedWorkspace.setIconForFileOptions(image, argv[1], 0);
  return ok ? 'Icon set on ' + argv[1] : 'macOS refused to set the icon';
}
JS
