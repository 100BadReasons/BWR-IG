"""`./ig.sh <command>`: the BWR Instagram tools.

Read-only:   whoami, pull, limit, queue list, queue check
Kendall only (needs a real terminal): approve, revoke
Publisher:   publish-due (run by the scheduler; posts only approved, unchanged, due items)
"""
import argparse
import datetime as dt
import json
import sys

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


def main(argv=None):
    p = argparse.ArgumentParser(prog="ig", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("whoami", help="check the token: account name and follower count")
    pull = sub.add_parser("pull", help="pull a week's insights into IG/Manager/Reports/raw/")
    pull.add_argument("--week", help="ISO week like 2026-W48 (default: last week)")
    sub.add_parser("limit", help="publishing quota used in the last 24 h")
    q = sub.add_parser("queue", help="list the publish queue")
    q.add_argument("action", nargs="?", choices=["list", "check"], default="list")
    a = sub.add_parser("approve", help="(Kendall, in Terminal) approve one queued post")
    a.add_argument("post_id")
    r = sub.add_parser("revoke", help="withdraw an approval")
    r.add_argument("post_id")
    pd = sub.add_parser("publish-due", help="publish approved posts whose time has come")
    pd.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)
    cfg = Config()
    handler = {"whoami": cmd_whoami, "pull": cmd_pull, "limit": cmd_limit, "queue": cmd_queue,
               "approve": cmd_approve, "revoke": cmd_revoke, "publish-due": cmd_publish_due}[args.cmd]
    try:
        handler(cfg, args)
    except ApiError as e:
        print(f"Instagram API error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
