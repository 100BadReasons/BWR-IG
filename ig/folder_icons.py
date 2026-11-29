"""Finder icons on post folders that are waiting for Kendall's review.

A post folder (Brand DNA/Instagram/Posts/<date>/<NN name>/) gets the BWR "ready to review" folder icon
while its queue item is valid and not yet approved (or changed since approval, so it needs another look).
The icon comes off once it's approved, posted, failed or taken out of the queue.

Folders are never renamed or moved, and nothing inside them changes except the hidden `Icon\\r` file
macOS keeps for a custom icon. Only folders this tool marked are ever cleared (it keeps a list in
Queue/.review_icons.json), so an icon set by hand elsewhere is left alone.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from . import queue

ASSETS = Path(__file__).resolve().parent / "assets"
SCRIPT = ASSETS / "folder_icon.js"
LOGO = ASSETS / "bwr_logo_red.png"
READY = ("waiting for approval", "changed since approval")
STATE_FILE = ".review_icons.json"


def ready_folders(queue_dir, posts_dir):
    """Post folders whose queue item is valid and waiting for review."""
    posts_dir = Path(posts_dir).resolve()
    out = set()
    for it in queue.items(queue_dir):
        try:
            if it.validate() or it.state() not in READY:
                continue
        except (OSError, ValueError, KeyError):
            continue
        for f in it.files():
            folder = f.resolve().parent
            if posts_dir in folder.parents:
                out.add(str(folder))
    return out


def osascript_applier(action, folders):
    """Set or clear the icon with AppKit, through osascript. Returns the folders it couldn't change."""
    if not folders:
        return []
    args = ["osascript", "-l", "JavaScript", str(SCRIPT), action]
    if action == "set":
        args.append(str(LOGO))
    out = subprocess.run(args + list(folders), capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        return list(folders)
    text = out.stdout.strip()
    return text.split("\n")[1:] if text.startswith("failed") else []


def available():
    return sys.platform == "darwin" and shutil.which("osascript") is not None


def sync(queue_dir, posts_dir, apply=None):
    """Bring the icons in line with the queue. Returns (added, removed, problems)."""
    apply = apply or osascript_applier
    queue_dir = Path(queue_dir)
    state_path = queue_dir / STATE_FILE
    try:
        marked = set(json.loads(state_path.read_text()))
    except (OSError, ValueError):
        marked = set()
    want = ready_folders(queue_dir, posts_dir)
    to_add = sorted(f for f in want - marked if Path(f).is_dir())
    to_clear = sorted(f for f in marked - want if Path(f).is_dir())
    problems = []
    failed_add = apply("set", to_add)
    failed_clear = apply("clear", to_clear)
    problems += [f"couldn't set icon: {f}" for f in failed_add]
    problems += [f"couldn't clear icon: {f}" for f in failed_clear]
    now = (marked | (set(to_add) - set(failed_add))) - (set(to_clear) - set(failed_clear))
    now = {f for f in now if Path(f).is_dir()}
    if now or state_path.exists():
        queue_dir.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(sorted(now), indent=2, ensure_ascii=False))
    added = [f for f in to_add if f not in failed_add]
    removed = [f for f in to_clear if f not in failed_clear]
    return added, removed, problems
