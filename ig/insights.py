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
