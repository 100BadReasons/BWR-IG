"""The publish queue: nothing goes up unless Kendall approved that exact post.

Layout, in IG/Manager/Queue/<post-id>/:
  item.json      written by the manager (or `ig queue add`): what to post and when
  approval.json  written only by `ig approve`, run by Kendall in a real terminal
  result.json    written by the publisher after it posts (or fails)

The approval stores a fingerprint of the files, caption, format, time and collaborators. If anything
changes after approval, the fingerprint no longer matches and the post is refused until re-approved.
"""
import datetime as dt
import getpass
import hashlib
import json
import os
import socket
import sys
from pathlib import Path

from .http import ApiError

FORMATS = ("IMAGE", "CAROUSEL", "REELS")
MAX_LATE = dt.timedelta(hours=6)  # a post more than this late (Mac asleep) waits for a new time


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def parse_time(value):
    t = dt.datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError(f"publish_at needs a time zone, e.g. 2026-12-02T18:00:00-05:00 (got {value})")
    return t


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Item:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.id = self.folder.name
        self.data = json.loads((self.folder / "item.json").read_text())

    # -- files ---------------------------------------------------------------------------------
    @property
    def approval_path(self):
        return self.folder / "approval.json"

    @property
    def result_path(self):
        return self.folder / "result.json"

    def approval(self):
        return json.loads(self.approval_path.read_text()) if self.approval_path.exists() else None

    def result(self):
        return json.loads(self.result_path.read_text()) if self.result_path.exists() else None

    def write_result(self, **fields):
        current = self.result() or {}
        current.update(fields)
        self.result_path.write_text(json.dumps(current, indent=2, ensure_ascii=False))

    # -- validation ----------------------------------------------------------------------------
    def files(self):
        return [Path(p).expanduser() for p in self.data.get("files", [])]

    def validate(self):
        d, problems = self.data, []
        fmt = d.get("format")
        if fmt not in FORMATS:
            problems.append(f"format must be one of {FORMATS}")
        files = self.files()
        if not files:
            problems.append("no files")
        for p in files:
            if not p.exists():
                problems.append(f"missing file: {p}")
            if "originals" in p.parts:
                problems.append(f"{p.name} is from originals/ (carries GPS); use the graded export")
        if fmt == "IMAGE" and len(files) != 1:
            problems.append("IMAGE takes exactly one file")
        if fmt == "CAROUSEL" and not 2 <= len(files) <= 10:
            problems.append("CAROUSEL takes 2 to 10 files")
        if fmt == "REELS" and (len(files) != 1 or files[0].suffix.lower() not in (".mp4", ".mov")):
            problems.append("REELS takes one .mp4 or .mov")
        if fmt in ("IMAGE", "CAROUSEL") and any(p.suffix.lower() not in (".jpg", ".jpeg") for p in files):
            problems.append("photo posts must be JPEG")
        if not isinstance(d.get("caption"), str):
            problems.append("caption missing (an empty string is allowed for no caption)")
        elif len(d["caption"]) > 2200:
            problems.append("caption is over Instagram's 2,200 characters")
        try:
            parse_time(d.get("publish_at", ""))
        except (ValueError, TypeError) as e:
            problems.append(str(e) or "publish_at missing")
        if not d.get("review"):
            problems.append("no Brand QA review folder named (review)")
        return problems

    def fingerprint(self):
        d = self.data
        payload = {
            "format": d.get("format"),
            "caption": d.get("caption"),
            "publish_at": d.get("publish_at"),
            "collaborators": sorted(d.get("collaborators") or []),
            "thumb_offset_ms": d.get("thumb_offset_ms"),
            "files": [[p.name, sha256(p)] for p in self.files()],
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def state(self, at=None):
        res = self.result() or {}
        if res.get("status") in ("published", "publishing", "failed"):
            return res["status"]
        appr = self.approval()
        if not appr:
            return "waiting for approval"
        if appr.get("fingerprint") != self.fingerprint():
            return "changed since approval"
        when, at = parse_time(self.data["publish_at"]), at or now_utc()
        if when > at:
            return "approved, scheduled"
        if at - when > MAX_LATE:
            return "missed: set a new time and approve again"
        return "due"


def items(queue_dir):
    if not queue_dir.exists():
        return []
    return [Item(p) for p in sorted(queue_dir.iterdir()) if (p / "item.json").exists()]


# -- approval: a person at a keyboard, nothing else ----------------------------------------------
def approve(item, stdin=sys.stdin, out=sys.stdout, ask=input):
    if not stdin.isatty() or os.environ.get("CLAUDECODE") or os.environ.get("CLAUDE_CODE_ENTRYPOINT"):
        raise SystemExit("Approval has to be typed by Kendall in a terminal. Agents can't approve posts.")
    problems = item.validate()
    if problems:
        raise SystemExit("Can't approve " + item.id + ":\n  - " + "\n  - ".join(problems))
    d = item.data
    print(f"\n{item.id}\n  format:  {d['format']}\n  when:    {d['publish_at']}\n  review:  {d['review']}", file=out)
    if d.get("collaborators"):
        print(f"  collab:  {', '.join(d['collaborators'])}", file=out)
    print("  files:", file=out)
    for p in item.files():
        print(f"    {p}", file=out)
    print("  caption:\n" + "\n".join("    | " + line for line in d["caption"].split("\n")), file=out)
    typed = ask(f"\nType the post id ({item.id}) to approve it, anything else to cancel: ").strip()
    if typed != item.id:
        print("Not approved.", file=out)
        return False
    item.approval_path.write_text(json.dumps({
        "fingerprint": item.fingerprint(),
        "approved_at": now_utc().isoformat(timespec="seconds"),
        "by": getpass.getuser(),
        "host": socket.gethostname(),
    }, indent=2))
    print(f"Approved. It goes up at {d['publish_at']} if nothing changes before then.", file=out)
    return True


def revoke(item):
    if item.approval_path.exists():
        item.approval_path.rename(item.folder / f"approval.revoked-{now_utc():%Y%m%dT%H%M%SZ}.json")
        return True
    return False


# -- publishing ----------------------------------------------------------------------------------
def publish(item, graph, host_factory, posted_log=None, at=None, keep_hosted=False):
    """Publish one item if, and only if, it is approved, unchanged and due."""
    state = item.state(at)
    if state != "due":
        return state
    if item.validate():
        item.write_result(status="failed", error="invalid: " + "; ".join(item.validate()))
        return "failed"
    d, fmt = item.data, item.data["format"]
    item.write_result(status="publishing", started_at=now_utc().isoformat(timespec="seconds"))
    try:
        limit = graph.publishing_limit()
        quota = (limit.get("config") or {}).get("quota_total")
        if quota is not None and limit.get("quota_usage", 0) >= quota:
            raise ApiError(f"Publishing limit reached ({limit.get('quota_usage')}/{quota} in 24 h)")
        collab = d.get("collaborators") or None
        if fmt == "REELS":
            container, uri = graph.reel_container_resumable(d["caption"], thumb_offset_ms=d.get("thumb_offset_ms"),
                                                            collaborators=collab)
            item.write_result(container_id=container)
            graph.upload_video(uri, str(item.files()[0]))
        else:
            urls = d.get("media_urls") or {}
            host = None
            resolved = []
            for p in item.files():
                url = urls.get(p.name)
                if not url:
                    host = host or host_factory()
                    url = host.upload(str(p), alt=d.get("alt_text", ""))
                resolved.append(url)
            item.write_result(media_urls=dict(zip([p.name for p in item.files()], resolved)))
            if fmt == "IMAGE":
                container = graph.image_container(resolved[0], caption=d["caption"], alt_text=d.get("alt_text"))
                if collab:
                    raise ApiError("Collaborators are only supported here on carousels and Reels")
            else:
                children = [graph.image_container(u, carousel_item=True) for u in resolved]
                for c in children:
                    graph.wait_until_ready(c)
                container = graph.carousel_container(children, d["caption"], collaborators=collab)
            item.write_result(container_id=container)
        graph.wait_until_ready(container)
        media_id = graph.publish_container(container)
        info = graph.permalink(media_id)
    except (ApiError, OSError, SystemExit) as e:
        item.write_result(status="failed", error=str(e), failed_at=now_utc().isoformat(timespec="seconds"))
        return "failed"
    item.write_result(status="published", media_id=media_id, permalink=info.get("permalink"),
                      published_at=info.get("timestamp") or now_utc().isoformat(timespec="seconds"))
    if posted_log is not None:
        _log_posted(posted_log, item, info.get("permalink"))
    if fmt != "REELS" and host is not None and keep_hosted is False:
        try:
            item.write_result(hosted_files_deleted=host.cleanup())
        except (ApiError, OSError) as e:
            item.write_result(cleanup_error=str(e))
    return "published"


def _log_posted(path, item, permalink):
    d = item.data
    caption = d["caption"].replace("\n", " ").replace("|", "\\|")
    folder = str(Path(d["files"][0]).expanduser().parent)
    row = f"| {now_utc():%Y-%m-%d} | {item.id} | {d['format']} | {folder} | {caption} | {permalink or ''} |\n"
    with open(path, "a") as f:
        f.write(row)
