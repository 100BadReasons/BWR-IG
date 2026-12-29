"""Build the dashboard page: the Instagram recap plus a preview of what's queued and what's next.

`./ig.sh dashboard` reads only local files, makes no API calls, and writes one self-contained HTML
page. The weekly manager run publishes that page as a private claude.ai artifact. The page shows
numbers and previews; approving still happens in Terminal.

Inputs (all optional; a missing one becomes an empty state on the page):
  IG/Manager/Reports/raw/<week>.json      from `ig.sh pull`
  IG/Manager/Reports/raw/stories/*.json   from `ig.sh stories`
  IG/Manager/Reports/raw/grid/            from `ig.sh grid`: the live posts, for the profile view
  IG/Manager/Reports/raw/shopify.json     written by the analytics agent from the Shopify connector
  IG/Manager/Queue/<post-id>/             the publish queue
  IG/Manager/holds.md, posted.md
  Brand DNA/Instagram/Posts/<date>/<NN name>/   posts, previewed until they're queued or posted
  Brand DNA/Instagram/Posts/<date>/<files>       finished photos or videos dropped straight in, one post each

Slides are shrunk to small previews. Nothing from an `originals/` folder is ever read.
"""
import base64
import datetime as dt
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import queue as q

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "dashboard_template.html"
AVATAR = HERE / "assets" / "avatar.jpg"  # the account's profile picture, for the Instagram-style panel
PREVIEW_PX = 540
NEW_YORK = "America/New_York"


# -- small helpers ---------------------------------------------------------------------------------
def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, list):  # a per-day series: total it
        vals = [x for x in v if isinstance(x, (int, float))]
        return sum(vals) if vals else None
    return None


def _read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def _key(text):
    """'01 Charmd' and "1 Charm'd" -> '1charmd'; '&' reads as 'and'."""
    t = re.sub(r"[^a-z0-9]", "", text.lower().replace("&", "and"))
    return t.lstrip("0")


def _safe_source(path, exts):
    p = Path(path)
    return p.suffix.lower() in exts and "originals" not in p.parts and p.exists()


def _safe_image(path):
    # .png covers Quick Look's video stills; .heic/.tif raw photos dropped straight into a batch
    return _safe_source(path, (".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff"))


def preview_data_uri(path, px=PREVIEW_PX):
    """A small JPEG preview as a data: URI, or None if no image tool is available.

    Uses macOS `sips`, or Pillow if it's installed. Re-encoding drops any metadata, and files from
    `originals/` (which carry the store's GPS) are refused outright.
    """
    if not _safe_image(path):
        return None
    data = None
    try:
        from PIL import Image  # optional

        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((px, px * 2))
            import io

            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=70, optimize=True, progressive=True)
            data = buf.getvalue()
    except ImportError:
        sips = shutil.which("sips")
        if sips:
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "p.jpg"
                res = subprocess.run([sips, "-s", "format", "jpeg", "-s", "formatOptions", "70",
                                      "--resampleWidth", str(px), str(path), "--out", str(out)],
                                     capture_output=True)
                if res.returncode == 0 and out.exists():
                    data = out.read_bytes()
    except OSError:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(data).decode() if data else None


# -- analytics -------------------------------------------------------------------------------------
def load_weeks(raw_dir):
    weeks = []
    for path in sorted(Path(raw_dir).glob("*-W*.json")):
        rep = _read_json(path)
        if not rep or "week" not in rep:
            continue
        ai = rep.get("account_insights") or {}
        acct = rep.get("account") or {}
        split = ai.get("follows_and_unfollows_split") or {}
        follows = sum(v for k, v in split.items() if "NON" not in k.upper())
        unfollows = sum(v for k, v in split.items() if "NON" in k.upper())
        weeks.append({
            "week": rep["week"], "since": rep.get("since"), "until": rep.get("until"),
            "pulled_at": rep.get("pulled_at"),
            "followers": acct.get("followers_count"), "media_count": acct.get("media_count"),
            "username": acct.get("username"), "following": acct.get("follows_count"),
            "name": acct.get("name"), "biography": acct.get("biography"), "website": acct.get("website"),
            "reach": _num(ai.get("reach")), "views": _num(ai.get("views")),
            "profile_views": _num(ai.get("profile_views")), "website_clicks": _num(ai.get("website_clicks")),
            "accounts_engaged": _num(ai.get("accounts_engaged")),
            "total_interactions": _num(ai.get("total_interactions")),
            "follows": follows if split else None, "unfollows": unfollows if split else None,
            "posts": len(rep.get("media") or []),
            "demographics": rep.get("demographics") or {},
            "errors": rep.get("errors") or [],
            "media": rep.get("media") or [],
        })
    return weeks


def load_months(raw_dir):
    """Monthly account totals from `ig.sh months` (Reports/raw/periods/months.json), or None."""
    rep = _read_json(Path(raw_dir) / "periods" / "months.json")
    if not rep or not rep.get("months"):
        return None
    return {"pulled_at": rep.get("pulled_at"), "months": rep["months"],
            "errors": [e.get("what") for e in rep.get("errors") or []]}


def collect_posts(weeks):
    """Every post seen in any pull, newest numbers win (a later re-pull of a week replaces it)."""
    by_id = {}
    for w in weeks:
        for m in w["media"]:
            if not m.get("id"):
                continue
            met = m.get("metrics") or {}
            watch = _num(met.get("ig_reels_avg_watch_time"))
            row = {
                "id": m["id"], "week": w["week"], "timestamp": m.get("timestamp"),
                "type": m.get("media_product_type") if m.get("media_product_type") == "REELS" else m.get("media_type"),
                "caption": m.get("caption_first_line") or "", "permalink": m.get("permalink"),
                "reach": _num(met.get("reach")), "views": _num(met.get("views")),
                "likes": _num(met.get("likes")), "comments": _num(met.get("comments")),
                "saved": _num(met.get("saved")), "shares": _num(met.get("shares")),
                "follows": _num(met.get("follows")),
                "save_rate": m.get("save_rate"), "share_rate": m.get("share_rate"),
                "avg_watch_s": round(watch / 1000, 1) if watch is not None else None,
                "skip_rate": _num(met.get("reels_skip_rate")),
                "pulled_at": w.get("pulled_at"),
            }
            prev = by_id.get(m["id"])
            if not prev or (row["pulled_at"] or "") >= (prev["pulled_at"] or ""):
                by_id[m["id"]] = row
    return sorted(by_id.values(), key=lambda r: r["timestamp"] or "", reverse=True)


def load_stories(stories_dir, limit=30):
    rows = []
    for path in Path(stories_dir).glob("*.json"):
        st = _read_json(path)
        if not st:
            continue
        met, nav = st.get("metrics") or {}, st.get("navigation") or {}

        def nav_get(*names):
            vals = [v for k, v in nav.items() if k.lower() in names]
            return sum(vals) if vals else None

        rows.append({
            "id": st.get("id"), "timestamp": st.get("timestamp"), "type": st.get("media_type"),
            "permalink": st.get("permalink"), "captured_at": st.get("captured_at"),
            "reach": _num(met.get("reach")), "views": _num(met.get("views")),
            "replies": _num(met.get("replies")), "shares": _num(met.get("shares")),
            "taps_forward": nav_get("tap_forward"), "taps_back": nav_get("tap_back"),
            "exits": nav_get("tap_exit"), "swipes_away": nav_get("swipe_forward"),
        })
    rows.sort(key=lambda r: r["timestamp"] or "", reverse=True)
    return rows[:limit]


def load_grid(grid_dir, px=360):
    data = _read_json(Path(grid_dir) / "grid.json") or {}
    rows = []
    for m in data.get("media") or []:
        image = Path(grid_dir) / m["image"] if m.get("image") else None
        rows.append({
            "id": m.get("id"), "timestamp": m.get("timestamp"), "permalink": m.get("permalink"),
            "type": "REELS" if m.get("media_product_type") == "REELS" else m.get("media_type"),
            "likes": m.get("like_count"), "comments": m.get("comments_count"),
            "caption": m.get("caption") or "",
            "image": preview_data_uri(image, px=px) if image else None,
        })
    return {"pulled_at": data.get("pulled_at"), "media": rows}


# -- queue, holds, built posts ---------------------------------------------------------------------
def load_holds(path):
    text = Path(path).read_text() if Path(path).exists() else ""
    m = re.search(r"^## Open\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    holds = []
    for line in (m.group(1) if m else "").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or not re.fullmatch(r"H\d+", cells[0]):
            continue
        question = cells[1].replace("**", "")
        title, _, rest = question.partition(".")
        if not rest.strip():  # no lead-in sentence: the whole question is the title
            title, rest = question, ""
        holds.append({"id": cells[0], "title": title.strip(), "question": rest.strip(),
                      "blocks": cells[2], "raised": cells[3] if len(cells) > 3 else ""})
    return holds


def holds_for(post_key, holds):
    by_id = {h["id"]: h for h in holds}
    found = []
    for h in holds:
        blocks = h["blocks"]
        same = re.match(r"same as (H\d+)", blocks, re.I)
        if same and same.group(1) in by_id:
            blocks = by_id[same.group(1)]["blocks"]
        if any(_key(part).startswith(post_key) for part in blocks.split(",") if _key(part)):
            found.append(h["id"])
    return found


def posted_folders(path):
    folders = set()
    if Path(path).exists():
        for line in Path(path).read_text().splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 4 and re.match(r"\d{4}-\d{2}-\d{2}$", cells[0]):
                folders.add(str(Path(cells[3]).expanduser()))
    return folders


def load_queue(queue_dir):
    rows = []
    for it in q.items(Path(queue_dir)):
        try:
            problems = it.validate()
            state = "invalid" if problems else it.state()
        except (OSError, ValueError, KeyError) as e:
            problems, state = [str(e)], "invalid"
        d = it.data
        res = it.result() or {}
        files = it.files()
        cover = Path(d["cover"]).expanduser() if d.get("cover") else None
        video = d.get("format") == "REELS" or (d.get("format") == "STORIES" and it.is_video)
        shown = [cover] if video and cover else files
        frame = None
        if video and not cover:
            guess = files[0].with_name("cover.jpg") if files else None
            shown = [guess] if guess and guess.exists() else []
            if not shown and files:
                # no cover image: show the frame the post will use as its cover (thumb_offset_ms), else a still
                frame = video_frame_uri(files[0], d.get("thumb_offset_ms"))
        rows.append({
            "id": it.id, "format": d.get("format"), "publish_at": d.get("publish_at"), "state": state,
            "problems": problems, "caption": d.get("caption") or d.get("story_text") or "", "review": d.get("review"),
            "collaborators": d.get("collaborators") or [], "permalink": res.get("permalink"),
            "error": res.get("error") if state == "failed" else None,
            "folders": sorted({str(p.parent) for p in files}),
            "files": [str(p) for p in files],
            "slides": [p.name for p in files],
            "images": [u for u in (preview_data_uri(p) for p in shown) if u] or ([frame] if frame else []),
        })
    rows.sort(key=lambda r: r["publish_at"] or "")
    return rows


VIDEO_EXT = (".mp4", ".mov")


def _reel_file(post):
    """The post's video, if it's a Reel: reel.mp4, else reel*.mp4/.mov (e.g. reel_draft.mp4), else its only video."""
    vids = sorted(p for p in post.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXT and not p.name.startswith("_"))
    if (post / "reel.mp4") in vids:
        return post / "reel.mp4"
    named = [p for p in vids if p.name.lower().startswith("reel")]
    if named:
        return named[0]
    return vids[0] if len(vids) == 1 else None


IMAGE_EXT = (".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff")


def _batch_date(name):
    """2026-11-29 or 2026-12-2 -> a date; anything else (Archive, _house-grade) -> None."""
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", name)
    if not m:
        return None
    try:
        return dt.date(*map(int, m.groups()))
    except ValueError:
        return None


def video_preview_uri(path, px=PREVIEW_PX):
    """A still from a video, via macOS Quick Look (`qlmanage`); None elsewhere."""
    if not _safe_source(path, VIDEO_EXT):
        return None
    ql = shutil.which("qlmanage")
    if not ql:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run([ql, "-t", "-s", str(px * 2), "-o", tmp, str(path)], capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return None
        thumbs = list(Path(tmp).glob("*.png"))
        return preview_data_uri(thumbs[0], px) if thumbs else None


def video_frame_uri(path, offset_ms=None, px=PREVIEW_PX):
    """The frame at offset_ms (the Reel's cover setting) via ffmpeg; else a Quick Look still."""
    if not _safe_source(path, VIDEO_EXT):
        return None
    ff = shutil.which("ffmpeg") or next((c for c in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg")
                                         if Path(c).exists()), None)
    if ff:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "f.jpg"
            try:
                subprocess.run([ff, "-v", "error", "-ss", "%.3f" % ((offset_ms or 0) / 1000), "-i", str(path),
                                "-frames:v", "1", "-vf", "scale=%d:-2" % (px * 2), "-y", str(out)],
                               capture_output=True, timeout=60)
            except (OSError, subprocess.SubprocessError):
                pass
            if out.exists() and out.stat().st_size:
                uri = preview_data_uri(out, px)
                if uri:
                    return uri
    return video_preview_uri(path, px)


def _raw_items(batch, when, skip_files=frozenset()):
    """Finished photos and videos dropped straight into a batch with no numbered folders: one post each.

    A file that's already queued or posted isn't shown again as built.
    """
    out = []
    files = sorted(p for p in batch.iterdir() if p.is_file() and not p.name.startswith((".", "_"))
                   and p.suffix.lower() in IMAGE_EXT + VIDEO_EXT and str(p) not in skip_files)
    for i, f in enumerate(files, 1):
        video = f.suffix.lower() in VIDEO_EXT
        uri = video_preview_uri(f) if video else preview_data_uri(f)
        out.append({
            "batch": batch.name, "batch_date": when.isoformat(), "number": i, "name": f.stem, "stage": "loose",
            "format": "REELS" if video else "IMAGE", "folder": str(batch), "caption": "",
            "slides": [f.name], "holds": [], "images": [uri] if uri else [],
        })
    return out


def load_built_posts(posts_dir, holds, skip_folders):
    """Posts in Brand DNA/Instagram/Posts that aren't queued or posted yet.

    Numbered folders (`04 Grip release`) are posts. A dated batch with no numbered folders (an edited
    reel dropped straight in, say) shows each file as its own post, so new work doesn't go unseen.
    """
    out = []
    root = Path(posts_dir)
    if not root.exists():
        return out
    batches = sorted(((d, p) for p in root.iterdir() if p.is_dir() for d in [_batch_date(p.name)] if d),
                     key=lambda dp: dp[0], reverse=True)
    for when, batch in batches:
        posts = sorted(p for p in batch.iterdir() if p.is_dir() and re.match(r"\d+ ", p.name))
        if not posts:
            out.extend(_raw_items(batch, when, skip_folders))
            continue
        for post in posts:
            if str(post) in skip_folders:
                continue
            slides = sorted(p for p in post.iterdir()
                            if p.suffix.lower() in (".jpg", ".jpeg") and not p.name.startswith(("_", "cover")))
            reel = _reel_file(post)
            if reel:
                cover = post / "cover.jpg"
                fmt, shown = "REELS", [cover] if cover.exists() else slides[:1]
            elif slides:
                fmt, shown = ("IMAGE" if len(slides) == 1 else "CAROUSEL"), slides
            else:
                continue
            cap = post / "caption.txt"
            num, _, name = post.name.partition(" ")
            out.append({
                "batch": batch.name, "batch_date": when.isoformat(), "number": int(num), "name": name,
                "stage": "built", "format": fmt, "folder": str(post),
                "caption": cap.read_text().strip() if cap.exists() else "",
                "slides": [p.name for p in (slides if fmt != "REELS" else [reel])],
                "holds": holds_for(_key(post.name), holds),
                "images": [u for u in (preview_data_uri(p) for p in shown) if u],
            })
    return out


# -- audit: which posts beat the account's own typical reach, and what people send and save --------
FORMAT_NAMES = {"REELS": "Reels", "CAROUSEL_ALBUM": "Carousels", "IMAGE": "Single photos", "VIDEO": "Videos"}
MATURE_DAYS = 3      # newer posts are still collecting reach; they're scored but not part of the baseline
MIN_GROUP = 3        # fewer posts than this in a group: no verdict on it


def _median(vals):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2


def _ts(iso):
    try:
        return dt.datetime.strptime(iso, "%Y-%m-%dT%H:%M:%S%z")
    except (TypeError, ValueError):
        try:
            return dt.datetime.fromisoformat(iso)
        except (TypeError, ValueError):
            return None


def _r1(v):
    """One decimal, halves rounded up, so the page and the notes show the same number."""
    return None if v is None else float(int(v * 10 + 0.5 + 1e-9)) / 10


def _per100(n, reach):
    return round(100 * n / reach, 1) if n is not None and reach else None


def build_audit(raw, posts, now):
    """Rank posts by their outlier multiple (reach / the account's median reach) and per-reach sends and saves.

    Uses Reports/raw/audit/audit.json (`ig.sh audit`) when it exists, else the posts from the weekly pulls.
    """
    src = _read_json(Path(raw) / "audit" / "audit.json")
    rows = []
    if src and src.get("media"):
        for m in src["media"]:
            met = m.get("metrics") or {}
            watch = _num(met.get("ig_reels_avg_watch_time"))
            rows.append({
                "id": m.get("id"), "timestamp": m.get("timestamp"), "permalink": m.get("permalink"),
                "type": "REELS" if m.get("media_product_type") == "REELS" else m.get("media_type"),
                "caption": m.get("caption_first_line") or "",
                "reach": _num(met.get("reach")), "views": _num(met.get("views")),
                "likes": _num(met.get("likes")), "comments": _num(met.get("comments")),
                "saved": _num(met.get("saved")), "shares": _num(met.get("shares")),
                "follows": _num(met.get("follows")),
                "avg_watch_s": round(watch / 1000, 1) if watch is not None else None,
                "skip_rate": _num(met.get("reels_skip_rate")),
            })
        pulled_at, source = src.get("pulled_at"), "audit"
    else:
        rows = [dict(p) for p in posts]
        pulled_at, source = max((p.get("pulled_at") or "" for p in posts), default=None), "weekly pulls"
    rows = [r for r in rows if r.get("reach")]
    for r in rows:
        t = _ts(r.get("timestamp"))
        r["age_days"] = round((now - t).total_seconds() / 86400, 1) if t else None
        r["settling"] = r["age_days"] is not None and r["age_days"] < MATURE_DAYS
    base = [r for r in rows if not r["settling"]]
    median_reach = _median(r["reach"] for r in base)
    for r in rows:
        r["multiple"] = _r1(r["reach"] / median_reach) if median_reach else None
        r["sends_per100"] = _per100(r.get("shares"), r["reach"])
        r["saves_per100"] = _per100(r.get("saved"), r["reach"])
    rows.sort(key=lambda r: (r["multiple"] or 0, r["sends_per100"] or 0), reverse=True)

    # most posts get no sends or saves at all, so a median would read 0.0: use the account-wide rate
    # (all sends / all reach) and how many posts got any
    reach_sum = sum(r["reach"] for r in base)
    typical_sends = _per100(sum(r.get("shares") or 0 for r in base), reach_sum) if base else None
    typical_saves = _per100(sum(r.get("saved") or 0 for r in base), reach_sum) if base else None
    any_sends = sum(1 for r in base if r.get("shares"))
    any_saves = sum(1 for r in base if r.get("saved"))
    formats = []
    for t in sorted({r["type"] for r in base if r.get("type")}):
        g = [r for r in base if r["type"] == t]
        formats.append({"type": t, "name": FORMAT_NAMES.get(t, t), "n": len(g),
                        "multiple": _r1(_median(r["multiple"] for r in g)),
                        "sends_per100": _per100(sum(r.get("shares") or 0 for r in g), sum(r["reach"] for r in g)),
                        "saves_per100": _per100(sum(r.get("saved") or 0 for r in g), sum(r["reach"] for r in g))})
    more, stop = _audit_notes(base, formats, typical_sends, typical_saves, median_reach)
    return {
        "source": source, "pulled_at": pulled_at, "scored": len(rows), "baseline_n": len(base),
        "median_reach": median_reach, "typical_sends_per100": typical_sends, "typical_saves_per100": typical_saves,
        "any_sends": any_sends, "any_saves": any_saves,
        "formats": formats, "posts": rows, "more": more, "stop": stop,
    }


def _quote(r):
    c = (r.get("caption") or "").strip()
    return f"“{c[:60]}{'…' if len(c) > 60 else ''}”" if c else "the no-caption post"


def _audit_notes(base, formats, typical_sends, typical_saves, median_reach):
    """Plain-language 'do more' and 'stop or rethink' notes. Each says how many posts it rests on."""
    more, stop = [], []
    if len(base) < MIN_GROUP:
        return more, stop
    judged = [f for f in formats if f["n"] >= MIN_GROUP and f["multiple"] is not None]
    if len(judged) >= 2:
        judged.sort(key=lambda f: f["multiple"], reverse=True)
        top, low = judged[0], judged[-1]
        if top["multiple"] >= 1.15:
            more.append(f"{top['name']}: a typical one reaches {top['multiple']:.1f}× your usual audience "
                        f"({top['n']} posts).")
        if low["multiple"] <= 0.85 and low is not top:
            stop.append(f"{low['name']}: a typical one reaches only {low['multiple']:.1f}× your usual audience "
                        f"({low['n']} posts). Post fewer, or change how you make them.")
    winners = [r for r in base if (r["multiple"] or 0) >= 2]
    for r in sorted(winners, key=lambda r: r["multiple"], reverse=True)[:2]:
        extra = ""
        if r["sends_per100"] and typical_sends and r["sends_per100"] > typical_sends:
            extra = f", and people sent it {r['sends_per100']:.1f} times per 100 reached"
        more.append(f"Make more like {_quote(r)}: {r['multiple']:.1f}× your usual reach{extra}.")
    # a rate on a post few people saw is noise: only posts that reached at least a typical audience count
    big = [r for r in base if median_reach and r["reach"] >= median_reach]
    if typical_sends is not None:
        sent = [r for r in big if r["sends_per100"] and r["sends_per100"] >= max(2 * typical_sends, 1)]
        for r in sorted(sent, key=lambda r: r["sends_per100"], reverse=True)[:1]:
            if r not in winners:
                more.append(f"{_quote(r)} got sent {r['sends_per100']:.1f} times per 100 reached, "
                            f"against {typical_sends:.1f} across your posts. Sends drive new reach; find the next one.")
    if typical_saves is not None:
        saved = [r for r in big if r["saves_per100"] and r["saves_per100"] >= max(2 * typical_saves, 1)]
        for r in sorted(saved, key=lambda r: r["saves_per100"], reverse=True)[:1]:
            if r not in winners:
                more.append(f"{_quote(r)} got saved {r['saves_per100']:.1f} times per 100 reached, "
                            f"against {typical_saves:.1f} across your posts. Saves mean people want to come back to it.")
    flops = [r for r in base if (r["multiple"] or 0) <= 0.5]
    if len(flops) >= MIN_GROUP:
        stop.append(f"{len(flops)} of {len(base)} posts reached half your usual audience or less. "
                    f"Compare them with the top of the list below before the next batch.")
    zero = [r for r in base if r.get("shares") == 0 and r.get("saved") == 0]
    if len(zero) >= MIN_GROUP:
        stop.append(f"{len(zero)} posts got no sends and no saves. Likes alone don't grow the account.")
    return more, stop


# -- assemble --------------------------------------------------------------------------------------
def build_data(manager_dir, posts_dir, now=None):
    manager_dir, now = Path(manager_dir), now or dt.datetime.now(dt.timezone.utc)
    raw = manager_dir / "Reports" / "raw"
    # a week still in progress would read as a bad week: leave it out until it's over
    weeks = [w for w in load_weeks(raw) if not w.get("until") or dt.datetime.fromisoformat(w["until"]) <= now]
    holds = load_holds(manager_dir / "holds.md")
    queue_rows = load_queue(manager_dir / "Queue")
    skip = (posted_folders(manager_dir / "posted.md") | {f for r in queue_rows for f in r["folders"]}
            | {f for r in queue_rows for f in r.get("files", [])})
    latest = weeks[-1] if weeks else None
    posts = collect_posts(weeks)
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "timezone": NEW_YORK,
        "account": {k: (latest or {}).get(k) for k in ("username", "followers", "following", "media_count",
                                                        "name", "biography", "website")},
        "weeks": [{k: v for k, v in w.items() if k not in ("media", "demographics", "errors")} for w in weeks],
        "months": load_months(raw),
        "errors": (latest or {}).get("errors", []),
        "demographics": (latest or {}).get("demographics", {}),
        "posts": posts,
        "audit": build_audit(raw, posts, now),
        "stories": load_stories(raw / "stories"),
        "grid": load_grid(raw / "grid"),
        "store": _read_json(raw / "shopify.json"),
        "queue": queue_rows,
        "built": load_built_posts(posts_dir, holds, skip),
        "holds": holds,
    }


def render(data):
    html = TEMPLATE.read_text()
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    avatar = "data:image/jpeg;base64," + base64.b64encode(AVATAR.read_bytes()).decode()
    return html.replace("/*__DATA__*/null", blob).replace("__AVATAR_URI__", avatar)


def write(manager_dir, posts_dir, out_path, now=None):
    data = build_data(manager_dir, posts_dir, now=now)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render(data))
    return out_path, data
