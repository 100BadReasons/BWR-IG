"""How well the process is working: the last four finished weeks against the four before.

Local files only, no API calls. Reads what `ig.sh pull`, `ig.sh audit` and the analytics agent already
saved, plus the publish queue, and writes facts for the bwr-ig-judge agent. It gives no verdicts.
"""
import datetime as dt
import json
from pathlib import Path

from . import dashboard as dash
from . import queue as q

WINDOW = 4        # weeks in each window
FLOOR = 2         # grid posts a week
RUNWAY_DAYS = 14
ADD_UP = ("posts", "views", "profile_views", "website_clicks", "total_interactions", "follows", "unfollows")


def _weeks_ending(monday, n):
    """The n ISO weeks before `monday`, oldest first, as (label, Monday)."""
    out = []
    for i in range(n, 0, -1):
        start = monday - dt.timedelta(weeks=i)
        y, w, _ = start.isocalendar()
        out.append((f"{y}-W{w:02d}", start))
    return out


def _total(rows, key, expected=None):
    """The sum, or None if any row lacks the number: a partial sum would read as a real drop."""
    vals = [r.get(key) for r in rows]
    if not vals or None in vals or (expected is not None and len(vals) != expected):
        return None
    return sum(vals)


def _per100(a, b):
    return round(100 * a / b, 1) if a is not None and b else None


def _window(labels, weeks, store):
    by = {}
    for w in weeks:
        # a pull whose media list failed saves an empty list: that's an unknown count, not zero posts
        failed = any(e.get("what") == "media list" for e in w.get("errors") or [])
        by[w["week"]] = {**w, "posts": None} if failed else w
    rows = [by[label] for label, _ in labels if label in by]
    out = {"weeks": [label for label, _ in labels],
           "missing_weeks": [label for label, _ in labels if label not in by]}
    out["incomplete"] = {k: gaps for k in ADD_UP + ("reach",)
                         if (gaps := [r["week"] for r in rows if r.get(k) is None])}
    out.update({k: _total(rows, k, WINDOW) for k in ADD_UP})
    known = out["follows"] is not None and out["unfollows"] is not None
    out["net_follows"] = out["follows"] - out["unfollows"] if known else None
    out["posts_per_week"] = {r["week"]: r.get("posts") for r in rows}
    # reach counts people once per week, so these can't be added into one number of people
    out["reach_by_week"] = {r["week"]: r.get("reach") for r in rows}
    out["profile_visits_per_100_views"] = _per100(out["profile_views"], out["views"])
    out["follows_per_100_profile_visits"] = _per100(out["follows"], out["profile_views"])
    mondays = {start.isoformat() for _, start in labels}
    shop = [r for r in (store or {}).get("weekly") or [] if r.get("week_start") in mondays]
    out["store_weeks_known"] = len(shop)
    for k in ("sessions", "orders", "revenue"):
        out["store_" + k] = _total(shop, k, WINDOW)
    return out


def _formats(posts):
    out = []
    for t in sorted({p["type"] for p in posts if p.get("type")}):
        g = [p for p in posts if p["type"] == t]
        out.append({"type": t, "posts": len(g), "median_reach": dash._median(p["reach"] for p in g),
                    "sends": _total(g, "shares"), "saves": _total(g, "saved")})
    return out


def _failed_attempts(folder):
    """The step each earlier failed run stopped at. A run tried again later is kept as result.failed-<time>.json."""
    steps = []
    for path in sorted(folder.glob("result.failed*.json")):
        try:
            steps.append(json.loads(path.read_text()).get("failed_step") or "unknown")
        except (OSError, ValueError, AttributeError):
            steps.append("unknown")
    return steps


def read_queue(queue_dir, now):
    """One plain row per queue item. Reads approvals; never writes one."""
    rows = []
    for it in q.items(Path(queue_dir)):
        d, res, problems = it.data, {}, []
        approved_at = None
        try:
            res = it.result() or {}
            approved_at = (it.approval() or {}).get("approved_at")
            state = it.state(now)
            if state != "published":
                problems = it.validate()
        except (OSError, ValueError, KeyError, TypeError) as e:
            state, problems = "unreadable", [str(e)]
        rows.append({
            "id": it.id, "format": d.get("format"), "publish_at": d.get("publish_at"), "state": state,
            "problems": problems, "review": d.get("review") or "", "caption": d.get("caption") or "",
            "approved_at": approved_at, "published_at": res.get("published_at"),
            "permalink": res.get("permalink"), "error": res.get("error") if state == "failed" else None,
            "upload_retries": len(res.get("upload_failures") or []),
            "failed_attempts": _failed_attempts(it.folder),
        })
    return rows


def _when(iso):
    t = dash._ts(iso)
    return t if t is None or t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def _hours(later, earlier):
    a, b = _when(later), _when(earlier)
    return round((a - b).total_seconds() / 3600, 1) if a and b else None


def _process(queue_rows, posts, now_window, since, until, now):
    grid = [r for r in queue_rows if r["format"] != "STORIES"]
    due = [r for r in grid if (t := _when(r["publish_at"])) and since <= t < until]
    out = [r for r in due if r["state"] == "published"]
    horizon = now + dt.timedelta(days=RUNWAY_DAYS)
    ahead = [r for r in grid if (t := _when(r["publish_at"])) and now <= t < horizon and r["state"] != "published"]
    # gaps run from the window's start to its end, so a silent start or finish counts
    marks = [since] + sorted(p["at"] for p in posts) + [until]
    counts = {w: n for w, n in now_window["posts_per_week"].items() if n is not None}
    return {
        "floor": FLOOR,
        "weeks_floor_met": sum(1 for n in counts.values() if n >= FLOOR),
        "weeks_counted": len(counts),
        "longest_gap_days": round(max((b - a).total_seconds() for a, b in zip(marks, marks[1:])) / 86400, 1),
        "queued_posts_due": len(due),
        "queued_posts_published": len(out),
        "not_published": [{k: r[k] for k in ("id", "state", "error", "problems")} for r in due
                          if r["state"] != "published"],
        "hours_late": {r["id"]: _hours(r["published_at"], r["publish_at"]) for r in out if r["published_at"]},
        "upload_retries": {r["id"]: r["upload_retries"] for r in due if r["upload_retries"]},
        "failed_attempts": {r["id"]: r["failed_attempts"] for r in due if r["failed_attempts"]},
        "approval_lead_hours": {r["id"]: _hours(r["publish_at"], r["approved_at"]) for r in due if r["approved_at"]},
        "no_brand_qa": [r["id"] for r in out if not r["review"] or "no brand qa" in r["review"].lower()],
        "review_notes": {r["id"]: r["review"] for r in out},
        "placeholder_captions": [{"id": r["id"], "caption": r["caption"], "permalink": r["permalink"]}
                                 for r in out if q.is_placeholder(r["caption"])],
        "runway": {
            "days": RUNWAY_DAYS,
            "approved": [r["id"] for r in ahead if r["state"] == "approved, scheduled"],
            "not_approved": [{"id": r["id"], "state": r["state"]} for r in ahead
                             if r["state"] != "approved, scheduled"],
            "needed_for_floor": FLOOR * RUNWAY_DAYS // 7,
        },
    }


def assemble(weeks, audit, store, queue_rows, holds, now):
    """The scorecard, from data already loaded (see `build` for where it comes from)."""
    today = now.astimezone(dt.timezone.utc).date()
    monday = today - dt.timedelta(days=today.weekday())
    this, before = _weeks_ending(monday, WINDOW), _weeks_ending(monday - dt.timedelta(weeks=WINDOW), WINDOW)
    midnight = dt.time(tzinfo=dt.timezone.utc)
    since, until = dt.datetime.combine(this[0][1], midnight), dt.datetime.combine(monday, midnight)
    start_before = dt.datetime.combine(before[0][1], midnight)

    posts = []
    for p in audit.get("posts") or []:
        at = _when(p.get("timestamp"))
        if at:
            posts.append({**p, "at": at})
    recent = sorted((p for p in posts if since <= p["at"] < until), key=lambda p: p["at"])
    now_w, before_w = _window(this, weeks, store), _window(before, weeks, store)
    followers = next((w["followers"] for w in reversed(weeks) if w.get("followers") is not None), None)
    keep = ("timestamp", "type", "caption", "permalink", "reach", "multiple", "shares", "saved", "likes",
            "comments", "avg_watch_s", "skip_rate", "settling")
    return {
        "generated_at": now.isoformat(timespec="seconds"),
        "window": {"since": since.isoformat(), "until": until.isoformat(), "timezone": "UTC"},
        "comparable": not any(w["missing_weeks"] or w["incomplete"] for w in (now_w, before_w)),
        "followers": followers,
        "net_follows_per_week": round(now_w["net_follows"] / WINDOW, 1)
        if now_w["net_follows"] is not None else None,
        "growth": {"now": now_w, "before": before_w},
        "median_reach_all_posts": audit.get("median_reach"),
        "formats": _formats(recent),
        "formats_before": _formats([p for p in posts if start_before <= p["at"] < since]),
        "posts": [{k: p.get(k) for k in keep} for p in recent],
        "process": _process(queue_rows, recent, now_w, since, until, now),
        "open_holds": [{k: h.get(k) for k in ("id", "title", "raised")} for h in holds],
        "sources": {"audit_pulled_at": audit.get("pulled_at"), "store_pulled_at": (store or {}).get("pulled_at")},
    }


def build(manager_dir, now=None):
    manager_dir, now = Path(manager_dir), now or dt.datetime.now(dt.timezone.utc)
    raw = manager_dir / "Reports" / "raw"
    weeks = [w for w in dash.load_weeks(raw) if not w.get("until") or dt.datetime.fromisoformat(w["until"]) <= now]
    return assemble(weeks, dash.build_audit(raw, dash.collect_posts(weeks), now), dash._read_json(raw / "shopify.json"),
                    read_queue(manager_dir / "Queue", now), dash.load_holds(manager_dir / "holds.md"), now)


def write(manager_dir, now=None):
    card = build(manager_dir, now)
    out = Path(manager_dir) / "Reports" / "raw" / "scorecard" / f"{card['growth']['now']['weeks'][-1]}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(card, indent=2, ensure_ascii=False))
    return out, card
