"""`./ig.sh <command>`: the BWR Instagram tools.

Read-only:   whoami, pull, stories, grid, limit, queue list, queue check, dashboard, scorecard
Kendall only (needs a real terminal): approve, revoke
Publisher:   publish-due (run by the scheduler; posts only approved, unchanged, due items)
Offline:     comment-check (checks a drafted comment's text; touches nothing)
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from . import insights, queue
from .config import Config
from .graph import Graph
from .http import ApiError


def _week(value):
    if value:
        y, _, w = value.partition("-W")
        return int(y), int(w)
    last = dt.date.today() - dt.timedelta(days=7)
    y, w, _ = last.isocalendar()
    return y, w


def cmd_whoami(cfg, args):
    acct = Graph(cfg).account()
    print(json.dumps({k: acct.get(k) for k in ("username", "followers_count", "media_count")}, indent=2))


def cmd_pull(cfg, args):
    y, w = _week(args.week)
    report = insights.pull_week(Graph(cfg), y, w)
    path = insights.write_report(report, cfg.manager_dir)
    print(f"{report['week']}: {len(report['media'])} posts, {len(report['errors'])} errors -> {path}")
    for e in report["errors"]:
        print(f"  ! {e['what']}: {e['error']}")


def cmd_months(cfg, args):
    report = insights.pull_months(Graph(cfg), count=args.count)
    path = insights.write_months(report, cfg.manager_dir)
    print(f"{len(report['months'])} months, {len(report['errors'])} errors -> {path}")
    for e in report["errors"]:
        print(f"  ! {e['what']}: {e['error']}")


def cmd_stories(cfg, args):
    saved = insights.capture_stories(Graph(cfg), cfg.manager_dir, min_interval_s=args.min_interval)
    if saved is None:
        print("Stories: captured recently, skipped.")
    else:
        print(f"Stories: saved {saved} live stor{'y' if saved == 1 else 'ies'}.")


def cmd_grid(cfg, args):
    n, errors = insights.save_grid(Graph(cfg), cfg.manager_dir, limit=args.limit)
    print(f"Grid: saved {n} posts, {len(errors)} errors -> {cfg.manager_dir / 'Reports/raw/grid'}")
    for e in errors:
        print(f"  ! {e['what']}: {e['error']}")


def cmd_audit(cfg, args):
    n, errors = insights.save_audit(Graph(cfg), cfg.manager_dir, limit=args.limit)
    print(f"Audit: saved insights for {n} posts, {len(errors)} errors -> {cfg.manager_dir / 'Reports/raw/audit'}")
    for e in errors:
        print(f"  ! {e['what']}: {e['error']}")


def cmd_dashboard(cfg, args):
    from . import dashboard

    out = Path(args.out).expanduser() if args.out else cfg.manager_dir / "Dashboard" / "index.html"
    posts = Path(args.posts).expanduser() if args.posts else cfg.posts_dir
    path, data = dashboard.write(cfg.manager_dir, posts, out)
    size = path.stat().st_size / 1e6
    print(f"Dashboard: {len(data['weeks'])} weeks, {len(data['posts'])} posts, {len(data['queue'])} queued, "
          f"{len(data['built'])} built -> {path} ({size:.1f} MB)")


def cmd_scorecard(cfg, args):
    from . import scorecard

    path, card = scorecard.write(cfg.manager_dir)
    now, p = card["growth"]["now"], card["process"]
    print(f"Scorecard {now['weeks'][0]} to {now['weeks'][-1]}: {now['posts']} posts, floor met "
          f"{p['weeks_floor_met']} of {p['weeks_counted']} weeks, net follows {now['net_follows']} -> {path}")
    missing = card["growth"]["before"]["missing_weeks"] + now["missing_weeks"]
    if missing:
        print(f"  ! not pulled yet, so the two windows can't be compared: {', '.join(missing)}")


def cmd_limit(cfg, args):
    print(json.dumps(Graph(cfg).publishing_limit(), indent=2))


def cmd_queue(cfg, args):
    rows = queue.items(cfg.queue_dir)
    if not rows:
        print(f"Queue is empty ({cfg.queue_dir})")
    for it in rows:
        problems = it.validate()
        state = "invalid" if problems else it.state()
        print(f"{it.id:40} {it.data.get('format', '?'):9} {it.data.get('publish_at', '?'):26} {state}")
        if args.action == "check":
            for p in problems:
                print(f"    - {p}")


def _find(cfg, post_id):
    folder = cfg.queue_dir / post_id
    if not (folder / "item.json").exists():
        raise SystemExit(f"No queue item {post_id} in {cfg.queue_dir}")
    return queue.Item(folder)


def cmd_approve(cfg, args):
    queue.approve(_find(cfg, args.post_id))


def cmd_revoke(cfg, args):
    print("Approval revoked." if queue.revoke(_find(cfg, args.post_id)) else "It wasn't approved.")


def cmd_publish_due(cfg, args):
    from .shopify_host import ShopifyHost

    graph = Graph(cfg)
    posted_log = cfg.manager_dir / "posted.md"
    for it in queue.items(cfg.queue_dir):
        before = it.state()
        if before != "due":
            continue
        if args.dry_run:
            print(f"{it.id}: would publish now")
            continue
        outcome = queue.publish(it, graph, lambda: ShopifyHost(cfg), posted_log=posted_log,
                                keep_hosted=cfg.get("SHOPIFY_KEEP_FILES") == "1")
        res = it.result() or {}
        print(f"{it.id}: {outcome} {res.get('permalink') or res.get('error') or ''}".rstrip())
        if outcome == "failed" and res.get("maybe_live"):
            print("  It may already be live. Check the account before trying again.")


def main(argv=None):
    p = argparse.ArgumentParser(prog="ig", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("whoami", help="check the token: account name and follower count")
    pull = sub.add_parser("pull", help="pull a week's insights into IG/Manager/Reports/raw/")
    pull.add_argument("--week", help="ISO week like 2026-W48 (default: last week)")
    mo = sub.add_parser("months", help="pull account totals by calendar month, for the dashboard's month and year views")
    mo.add_argument("--count", type=int, default=12, help="how many months back, this one included (default 12)")
    st = sub.add_parser("stories", help="save the numbers of stories that are up now (they vanish after 24 h)")
    st.add_argument("--min-interval", type=int, default=0, metavar="SECONDS",
                    help="skip if the last capture is more recent than this")
    gr = sub.add_parser("grid", help="save the newest posts and their cover images for the dashboard")
    gr.add_argument("--limit", type=int, default=60)
    au = sub.add_parser("audit", help="save insights for the newest posts (outliers, sends and saves per reach)")
    au.add_argument("--limit", type=int, default=50)
    db = sub.add_parser("dashboard", help="build the dashboard page from local files (no API calls)")
    db.add_argument("--out", help="where to write the page (default: IG/Manager/Dashboard/index.html)")
    db.add_argument("--posts", help="the Brand DNA Instagram/Posts folder (default: next to IG/Manager)")
    sub.add_parser("scorecard", help="how the process did over the last 4 weeks, for the judge (no API calls)")
    sub.add_parser("limit", help="publishing quota used in the last 24 h")
    q = sub.add_parser("queue", help="list the publish queue")
    q.add_argument("action", nargs="?", choices=["list", "check"], default="list")
    a = sub.add_parser("approve", help="(Kendall, in Terminal) approve one queued post")
    a.add_argument("post_id")
    r = sub.add_parser("revoke", help="withdraw an approval")
    r.add_argument("post_id")
    pd = sub.add_parser("publish-due", help="publish approved posts whose time has come")
    pd.add_argument("--dry-run", action="store_true")
    cc = sub.add_parser("comment-check", help="check a drafted comment against the mechanical rules (offline)")
    cc.add_argument("comment")
    cc.add_argument("--reply", action="store_true", help="a reply under one of our own posts")
    args = p.parse_args(argv)
    if args.cmd == "comment-check":
        from . import comment_check

        return comment_check.main(args.comment, reply=args.reply)
    cfg = Config()
    handler = {"whoami": cmd_whoami, "pull": cmd_pull, "months": cmd_months, "stories": cmd_stories, "grid": cmd_grid, "audit": cmd_audit,
               "dashboard": cmd_dashboard, "scorecard": cmd_scorecard,
               "limit": cmd_limit, "queue": cmd_queue,
               "approve": cmd_approve, "revoke": cmd_revoke, "publish-due": cmd_publish_due}[args.cmd]
    try:
        handler(cfg, args)
    except ApiError as e:
        print(f"Instagram API error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
