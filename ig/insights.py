"""Pull a week's numbers into a JSON file the analytics agent writes its report from."""
import datetime as dt
import json

from .http import ApiError


def iso_week_bounds(year, week):
    start = dt.datetime.fromisocalendar(year, week, 1).replace(tzinfo=dt.timezone.utc)
    return start, start + dt.timedelta(days=7)


def pull_week(graph, year, week):
    start, end = iso_week_bounds(year, week)
    since, until = int(start.timestamp()), int(end.timestamp())
    report = {
        "week": f"{year}-W{week:02d}",
        "since": start.isoformat(),
        "until": end.isoformat(),
        "pulled_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "account": None,
        "account_insights": {},
        "demographics": {},
        "media": [],
        "errors": [],
    }
    try:
        report["account"] = graph.account()
    except ApiError as e:
        report["errors"].append({"what": "account", "error": str(e)})
    try:
        report["account_insights"], errs = graph.account_insights(since, until)
        report["errors"].extend({"what": f"account_insights.{k}", "error": v} for k, v in errs.items())
    except ApiError as e:
        report["errors"].append({"what": "account_insights", "error": str(e)})
    try:
        report["demographics"], errs = graph.follower_demographics()
        report["errors"].extend({"what": f"demographics.{k}", "error": v} for k, v in errs.items())
    except ApiError as e:
        report["errors"].append({"what": "demographics", "error": str(e)})
    try:
        media = graph.media_between(since, until)
    except ApiError as e:
        report["errors"].append({"what": "media list", "error": str(e)})
        media = []
    def in_week(m):
        try:
            t = dt.datetime.strptime(m.get("timestamp", ""), "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            return True
        return start <= t < end

    for m in filter(in_week, media):
        row = {k: m.get(k) for k in ("id", "timestamp", "media_type", "media_product_type", "permalink")}
        row["caption_first_line"] = (m.get("caption") or "").split("\n")[0][:125]
        try:
            row["metrics"], row["unsupported_metrics"] = graph.media_insights(m)
        except ApiError as e:
            row["metrics"], row["error"] = {}, str(e)
        reach = row["metrics"].get("reach")
        for name, metric in (("save_rate", "saved"), ("share_rate", "shares")):
            val = row["metrics"].get(metric)
            row[name] = round(100 * val / reach, 2) if reach and isinstance(val, (int, float)) else None
        report["media"].append(row)
    return report


def write_report(report, manager_dir):
    out_dir = manager_dir / "Reports" / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{report['week']}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    return path


def capture_stories(graph, manager_dir, min_interval_s=0, now=None):
    """Save the insights of every live story to Reports/raw/stories/<story id>.json.

    Stories lose their insights 24 h after they go up, so this runs from the scheduler. Each capture
    overwrites the last one for that story, so the file holds the latest numbers Instagram gave.
    Returns the number of stories saved, or None when the last capture is more recent than
    min_interval_s.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    out_dir = manager_dir / "Reports" / "raw" / "stories"
    stamp = out_dir / ".last_capture"
    if min_interval_s and stamp.exists():
        try:
            last = dt.datetime.fromisoformat(stamp.read_text().strip())
            if (now - last).total_seconds() < min_interval_s:
                return None
        except ValueError:
            pass
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    for st in graph.live_stories():
        row = {k: st.get(k) for k in ("id", "timestamp", "media_type", "permalink")}
        row["captured_at"] = now.isoformat(timespec="seconds")
        try:
            row["metrics"], row["unsupported_metrics"] = graph.media_insights(dict(st, media_product_type="STORY"))
        except ApiError as e:
            row["metrics"], row["error"] = {}, str(e)
        try:
            row["navigation"] = graph.story_navigation(st["id"])
        except ApiError as e:
            row["navigation"], row["navigation_error"] = {}, str(e)
        (out_dir / f"{st['id']}.json").write_text(json.dumps(row, indent=2, ensure_ascii=False))
        saved += 1
    stamp.write_text(now.isoformat(timespec="seconds"))
    return saved


def save_grid(graph, manager_dir, limit=60):
    """Save the newest posts on the grid, with a copy of each cover image, for the dashboard's profile view.

    Writes Reports/raw/grid/grid.json and Reports/raw/grid/<media id>.jpg. Image links from Instagram are
    signed and expire, so the images are downloaded once and kept; the links aren't stored.
    Returns (number of posts, list of errors).
    """
    out_dir = manager_dir / "Reports" / "raw" / "grid"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows, errors = [], []
    for m in graph.recent_media(limit=limit):
        row = {k: m.get(k) for k in ("id", "timestamp", "media_type", "media_product_type", "permalink",
                                     "like_count", "comments_count")}
        row["caption"] = (m.get("caption") or "")[:2200]
        url = m.get("thumbnail_url") if m.get("media_type") == "VIDEO" else m.get("media_url")
        img = out_dir / f"{m['id']}.jpg"
        if url and not img.exists():
            try:
                status, body = graph.http.send("GET", url)
                if status == 200 and body:
                    img.write_bytes(body)
                else:
                    errors.append({"what": f"image {m['id']}", "error": f"HTTP {status}"})
            except OSError as e:
                errors.append({"what": f"image {m['id']}", "error": str(e)})
        row["image"] = img.name if img.exists() else None
        rows.append(row)
    (out_dir / "grid.json").write_text(json.dumps({
        "pulled_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "media": rows, "errors": errors}, indent=2, ensure_ascii=False))
    return len(rows), errors


def save_audit(graph, manager_dir, limit=50):
    """Insights for the newest posts on the grid, for the dashboard's audit (outliers, sends and saves per reach).

    Read-only. Writes Reports/raw/audit/audit.json. Returns (number of posts, list of errors).
    """
    out_dir = manager_dir / "Reports" / "raw" / "audit"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows, errors = [], []
    for m in graph.recent_media(limit=limit):
        row = {k: m.get(k) for k in ("id", "timestamp", "media_type", "media_product_type", "permalink",
                                     "like_count", "comments_count")}
        row["caption_first_line"] = ((m.get("caption") or "").strip().splitlines() or [""])[0][:160]
        try:
            row["metrics"], row["unsupported"] = graph.media_insights(m)
        except ApiError as e:
            row["metrics"], row["unsupported"] = {}, []
            errors.append({"what": f"insights {m.get('id')}", "error": str(e)})
        rows.append(row)
    (out_dir / "audit.json").write_text(json.dumps({
        "pulled_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "media": rows, "errors": errors}, indent=2, ensure_ascii=False))
    return len(rows), errors
