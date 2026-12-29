import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path

from ig import insights, queue
from ig.config import Config
from ig.graph import Graph
from ig.http import ApiError, Http, redact

TOKEN = "EAAsecret123"


class FakeHttp(Http):
    """Records calls; answers from a list of (match, response) rules."""

    def __init__(self, rules):
        super().__init__(secrets=[TOKEN], sleep=lambda s: None)
        self.rules, self.calls = rules, []

    def send(self, method, url, data=None, headers=None):
        self.calls.append((method, url, data, headers))
        for match, resp in self.rules:
            if match(method, url, data):
                status, body = resp(method, url, data) if callable(resp) else resp
                return status, json.dumps(body).encode()
        return 404, json.dumps({"error": {"message": f"no rule for {method} {url}", "code": 1}}).encode()


def cfg(tmp):
    return Config(env={"IG_ACCESS_TOKEN": TOKEN, "IG_BUSINESS_ACCOUNT_ID": "1784", "IG_MANAGER_DIR": str(tmp)},
                  env_file="/nonexistent")


class TTY(io.StringIO):
    def isatty(self):
        return True


def make_item(root, fmt="CAROUSEL", n=2, when="2026-12-01T18:00:00-05:00", ext=".jpg"):
    folder = root / "Queue" / "2026-11-13-01-charmd"
    folder.mkdir(parents=True)
    files = []
    for i in range(n):
        f = root / f"0{i}_slide{ext}"
        f.write_bytes(b"jpegbytes%d" % i)
        files.append(str(f))
    (folder / "item.json").write_text(json.dumps({
        "format": fmt, "files": files, "caption": "Charm'd. shop new sh*t at link in bio",
        "publish_at": when, "review": "Instagram/Reviews/2026-11-28",
    }))
    return queue.Item(folder)


def approve(item):
    import os
    saved = {k: os.environ.pop(k) for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT") if k in os.environ}
    try:
        return queue.approve(item, stdin=TTY(), out=io.StringIO(), ask=lambda _: item.id)
    finally:
        os.environ.update(saved)


class RedactTest(unittest.TestCase):
    def test_token_never_in_errors(self):
        http = FakeHttp([(lambda m, u, d: True, (400, {"error": {"message": f"bad token {TOKEN}", "code": 190}}))])
        g = Graph(cfg(Path(tempfile.mkdtemp())), http=http)
        with self.assertRaises(ApiError) as e:
            g.account()
        self.assertNotIn(TOKEN, str(e.exception))
        self.assertEqual(redact(f"x{TOKEN}y", [TOKEN]), "x***y")


class InsightsTest(unittest.TestCase):
    def test_pull_week_drops_unsupported_metric(self):
        def insights_resp(m, url, d):
            if "metric=reach%2C" in url or "metric=reach," in url:
                return 400, {"error": {"message": "metric follows not supported", "code": 100}}
            metric = url.split("metric=")[1].split("&")[0]
            if metric == "follows":
                return 400, {"error": {"message": "unsupported", "code": 100}}
            val = {"reach": 200, "saved": 10, "shares": 4}.get(metric, 1)
            return 200, {"data": [{"name": metric, "values": [{"value": val}]}]}

        rules = [
            (lambda m, u, d: "/1784/media?" in u, (200, {"data": [{"id": "m1", "caption": "Bone ring.\nmore",
                                                                    "media_type": "IMAGE", "media_product_type": "FEED",
                                                                    "timestamp": "2026-11-24T23:00:00+0000"}]})),
            (lambda m, u, d: "/m1/insights" in u, insights_resp),
            (lambda m, u, d: "/1784/insights" in u, (200, {"data": [{"name": "reach", "total_value": {"value": 900}}]})),
            (lambda m, u, d: "/1784?" in u, (200, {"username": "badwithoutreason", "followers_count": 5000})),
        ]
        tmp = Path(tempfile.mkdtemp())
        report = insights.pull_week(Graph(cfg(tmp), http=FakeHttp(rules)), 2026, 48)
        row = report["media"][0]
        self.assertEqual(row["metrics"]["reach"], 200)
        self.assertIn("follows", row["unsupported_metrics"])
        self.assertEqual(row["save_rate"], 5.0)
        self.assertEqual(row["share_rate"], 2.0)
        self.assertEqual(row["caption_first_line"], "Bone ring.")
        path = insights.write_report(report, tmp)
        self.assertTrue(path.name == "2026-W48.json" and path.exists())


class SkipRateTest(unittest.TestCase):
    REEL = {"id": "r1", "media_product_type": "REELS"}

    def graph(self, skip):
        def resp(m, url, d):
            if "reels_skip_rate" in url:
                return skip
            return 200, {"data": [{"name": "reach", "values": [{"value": 300}]}]}
        http = FakeHttp([(lambda m, u, d: "/insights" in u, resp)])
        return Graph(cfg(tempfile.mkdtemp()), http=http), http

    def test_reels_get_a_skip_rate_and_photos_are_not_asked(self):
        g, http = self.graph((200, {"data": [{"name": "reels_skip_rate", "values": [{"value": 61.5}]}]}))
        self.assertEqual(g.media_insights(self.REEL)[0], {"reach": 300, "reels_skip_rate": 61.5})
        g.media_insights({"id": "p1", "media_product_type": "FEED"})
        self.assertEqual(sum("reels_skip_rate" in c[1] for c in http.calls), 1)

    def test_no_skip_rate_keeps_the_other_numbers_and_stops_asking(self):
        g, http = self.graph((400, {"error": {"message": "unsupported", "code": 100}}))
        for _ in range(3):
            metrics, unsupported = g.media_insights(self.REEL)
            self.assertEqual((metrics, unsupported), ({"reach": 300}, ["reels_skip_rate"]))
        self.assertEqual(sum("reels_skip_rate" in c[1] for c in http.calls), 1)


class MonthsTest(unittest.TestCase):
    def test_months_chunk_long_windows_and_keep_reach_honest(self):
        import urllib.parse
        windows = []

        def acct(m, url, d):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            since, until = int(q["since"]), int(q["until"])
            if until - since > 30 * 86400:
                return 400, {"error": {"message": "too long", "code": 100}}
            windows.append((since, until))
            if q.get("breakdown") == "follow_type":
                return 200, {"data": [{"name": "follows_and_unfollows", "total_value": {"value": 3, "breakdowns": [
                    {"results": [{"dimension_values": ["FOLLOWER"], "value": 2},
                                 {"dimension_values": ["NON_FOLLOWER"], "value": 1}]}]}}]}
            return 200, {"data": [{"name": q["metric"], "total_value": {"value": 10}}]}

        rules = [
            (lambda m, u, d: "/1784/media?" in u, (200, {"data": [
                {"id": "a", "timestamp": "2026-12-05T12:00:00+0000"}, {"id": "b", "timestamp": "2026-11-20T12:00:00+0000"}]})),
            (lambda m, u, d: "/1784/insights" in u, acct),
        ]
        now = dt.datetime(2026, 12, 28, 17, 0, tzinfo=dt.timezone.utc)
        rep = insights.pull_months(Graph(cfg(Path(tempfile.mkdtemp())), http=FakeHttp(rules)), count=3, now=now)
        months = {m["month"]: m for m in rep["months"]}
        self.assertEqual(list(months), ["2026-10", "2026-11", "2026-12"])
        self.assertEqual(rep["errors"], [])
        self.assertTrue(all(b - a <= 30 * 86400 for a, b in windows))
        oct_, nov, dec = months["2026-10"], months["2026-11"], months["2026-12"]
        self.assertEqual(oct_["reach"], 10)         # 31 days: reach comes from one 30-day window, not a sum
        self.assertEqual(oct_["reach_note"], "the last 30 days")
        self.assertEqual(oct_["views"], 20)         # views add up across the two windows
        self.assertEqual((oct_["follows"], oct_["unfollows"]), (4, 2))
        self.assertEqual(nov["reach"], 10)          # 30 days: one window
        self.assertNotIn("reach_note", nov)
        self.assertTrue(dec["partial"] and dec["until"].startswith("2026-12-28"))
        self.assertEqual((nov["posts"], dec["posts"]), (1, 1))


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_approval_requires_terminal(self):
        it = make_item(self.tmp)
        with self.assertRaises(SystemExit):
            queue.approve(it, stdin=io.StringIO(), out=io.StringIO(), ask=lambda _: it.id)
        self.assertIsNone(it.approval())

    def test_approval_refused_inside_claude(self):
        import os
        it = make_item(self.tmp)
        os.environ["CLAUDECODE"] = "1"
        try:
            with self.assertRaises(SystemExit):
                queue.approve(it, stdin=TTY(), out=io.StringIO(), ask=lambda _: it.id)
        finally:
            del os.environ["CLAUDECODE"]

    def test_wrong_id_typed_does_not_approve(self):
        it = make_item(self.tmp)
        import os
        saved = {k: os.environ.pop(k) for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT") if k in os.environ}
        try:
            self.assertFalse(queue.approve(it, stdin=TTY(), out=io.StringIO(), ask=lambda _: "yes"))
        finally:
            os.environ.update(saved)
        self.assertIsNone(it.approval())

    def test_states_and_change_after_approval(self):
        it = make_item(self.tmp)
        self.assertEqual(it.state(), "waiting for approval")
        approve(it)
        before = dt.datetime(2026, 12, 1, 12, tzinfo=dt.timezone.utc)
        after = dt.datetime(2026, 12, 2, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(it.state(before), "approved, scheduled")
        self.assertEqual(it.state(after), "due")
        much_later = dt.datetime(2026, 12, 3, 0, tzinfo=dt.timezone.utc)
        self.assertTrue(it.state(much_later).startswith("missed"))
        Path(it.data["files"][0]).write_bytes(b"edited")
        self.assertEqual(it.state(after), "changed since approval")
        it2 = queue.Item(it.folder)
        it2.data["caption"] = "different"
        Path(it.data["files"][0]).write_bytes(b"jpegbytes0")
        self.assertEqual(it2.state(after), "changed since approval")

    def test_validate_rejects_originals_and_bad_formats(self):
        it = make_item(self.tmp, fmt="IMAGE", n=2)
        problems = " ".join(it.validate())
        self.assertIn("exactly one", problems)
        it.data["files"] = [str(self.tmp / "originals" / "x.HEIC")]
        self.assertIn("originals", " ".join(it.validate()))
        it.data["publish_at"] = "2026-12-01T18:00:00"
        self.assertIn("time zone", " ".join(it.validate()))

    def _graph(self, extra=()):
        rules = list(extra) + [
            (lambda m, u, d: "content_publishing_limit" in u, (200, {"data": [{"quota_usage": 1, "config": {"quota_total": 50}}]})),
            (lambda m, u, d: m == "POST" and u.endswith("/1784/media") and b"is_carousel_item" in d, (200, {"id": "child"})),
            (lambda m, u, d: m == "POST" and u.endswith("/1784/media"), (200, {"id": "parent", "uri": "https://rupload.facebook.com/x"})),
            (lambda m, u, d: "fields=status_code" in u, (200, {"status_code": "FINISHED"})),
            (lambda m, u, d: u.endswith("/1784/media_publish"), (200, {"id": "media9"})),
            (lambda m, u, d: "/media9?" in u, (200, {"permalink": "https://instagram.com/p/abc", "timestamp": "2026-12-02T00:00:00+0000"})),
            (lambda m, u, d: "rupload" in u, (200, {"success": True})),
        ]
        http = FakeHttp(rules)
        return Graph(cfg(self.tmp), http=http, sleep=lambda s: None), http

    def test_unapproved_never_publishes(self):
        it = make_item(self.tmp)
        g, http = self._graph()
        at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: None, at=at), "waiting for approval")
        self.assertEqual(http.calls, [])

    def test_publish_carousel_with_hosting_and_cleanup(self):
        it = make_item(self.tmp)
        approve(it)

        class Host:
            def __init__(self):
                self.up, self.cleaned = [], False

            def upload(self, path, alt=""):
                self.up.append(path)
                return f"https://cdn.shopify.com/{Path(path).name}"

            def cleanup(self):
                self.cleaned = True
                return ["gid://1", "gid://2"]

        host = Host()
        g, http = self._graph()
        log = self.tmp / "posted.md"
        at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: host, posted_log=log, at=at), "published")
        self.assertEqual(len(host.up), 2)
        self.assertTrue(host.cleaned)
        res = it.result()
        self.assertEqual(res["permalink"], "https://instagram.com/p/abc")
        self.assertIn("2026-11-13-01-charmd", log.read_text())
        # second run does nothing
        self.assertEqual(queue.publish(it, g, lambda: host, at=at), "published")
        publishes = [c for c in http.calls if c[1].endswith("media_publish")]
        self.assertEqual(len(publishes), 1)
        self.assertFalse(any(TOKEN in json.dumps(res) for _ in [0]))

    def test_publish_reel_uploads_file_with_oauth_header(self):
        it = make_item(self.tmp, fmt="REELS", n=1, ext=".mp4")
        approve(it)
        g, http = self._graph()
        at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: None, at=at), "published")
        up = [c for c in http.calls if "rupload" in c[1]][0]
        self.assertEqual(up[3]["Authorization"], f"OAuth {TOKEN}")
        self.assertEqual(up[2], b"jpegbytes0")

    def _flaky_upload(self, fails, answer, refused_status="ERROR"):
        """Rules: each new container gets its own id, and the first `fails` uploads get `answer`."""
        n = {"containers": 0, "uploads": 0}

        def container(m, u, d):
            n["containers"] += 1
            return 200, {"id": f"c{n['containers']}", "uri": f"https://rupload.facebook.com/c{n['containers']}"}

        def upload(m, u, d):
            n["uploads"] += 1
            if n["uploads"] <= fails:
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return 200, {"success": True}

        def status(m, u, d):  # a refused container ends in `refused_status`; the one that got the video finishes
            number = int(u.split("/c")[1].split("?")[0])
            return 200, {"status_code": refused_status if number <= fails else "FINISHED"}

        return n, [(lambda m, u, d: m == "POST" and u.endswith("/1784/media"), container),
                   (lambda m, u, d: "rupload" in u, upload),
                   (lambda m, u, d: "/c" in u and "fields=status" in u, status)]

    REFUSED = (400, {"debug_info": {"retriable": False, "type": "ProcessingFailedError",
                                    "message": f"Request processing failed {TOKEN}"}})

    def test_refused_upload_starts_over_in_a_new_container_and_posts_once(self):
        for answer in (self.REFUSED, ConnectionResetError("reset"), (503, {})):
            with self.subTest(answer=str(answer)[:20]), tempfile.TemporaryDirectory() as tmp:
                it = make_item(Path(tmp), fmt="REELS", n=1, ext=".mp4")
                approve(it)
                n, rules = self._flaky_upload(2, answer)
                g, http = self._graph(extra=rules)
                at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
                self.assertEqual(queue.publish(it, g, lambda: None, at=at), "published")
                self.assertEqual(n, {"containers": 3, "uploads": 3})  # never resent into a used container
                sent = [c[2] for c in http.calls if c[1].endswith("media_publish")]
                self.assertEqual(len(sent), 1)
                self.assertIn(b"creation_id=c3", sent[0])
                self.assertEqual([f["container_id"] for f in it.result()["upload_failures"]], ["c1", "c2"])

    def test_stuck_container_is_left_for_a_new_one(self):
        it = make_item(self.tmp, fmt="REELS", n=1, ext=".mp4")
        approve(it)
        n, rules = self._flaky_upload(1, self.REFUSED, refused_status="IN_PROGRESS")
        g, http = self._graph(extra=rules)
        at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: None, at=at), "published")
        self.assertEqual(n, {"containers": 2, "uploads": 2})

    def test_upload_error_with_the_video_received_publishes_that_container(self):
        it = make_item(self.tmp, fmt="REELS", n=1, ext=".mp4")
        approve(it)
        n, rules = self._flaky_upload(99, self.REFUSED, refused_status="FINISHED")
        g, http = self._graph(extra=rules)
        at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: None, at=at), "published")
        self.assertEqual(n, {"containers": 1, "uploads": 1})
        sent = [c[2] for c in http.calls if c[1].endswith("media_publish")]
        self.assertEqual(len(sent), 1)
        self.assertIn(b"creation_id=c1", sent[0])
        self.assertTrue(it.result()["upload_failures"][0]["video_arrived_anyway"])

    def test_upload_refused_every_time_fails_with_instagrams_answer(self):
        it = make_item(self.tmp, fmt="REELS", n=1, ext=".mp4")
        approve(it)
        n, rules = self._flaky_upload(99, self.REFUSED)
        g, http = self._graph(extra=rules)
        at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: None, at=at), "failed")
        res = it.result()
        self.assertEqual((n["uploads"], res["failed_step"]), (3, "upload"))
        self.assertIn("Request processing failed", res["error"])
        self.assertIn("ProcessingFailedError", res["error_body"])
        self.assertNotIn("maybe_live", res)
        self.assertNotIn(TOKEN, json.dumps(res))
        self.assertFalse(any(c[1].endswith("media_publish") for c in http.calls))

    def test_failure_after_the_publish_call_says_it_may_be_live(self):
        for step, match in (("publish", lambda m, u, d: u.endswith("/media_publish")),
                            ("link", lambda m, u, d: "/media9?" in u)):
            with self.subTest(step=step), tempfile.TemporaryDirectory() as tmp:
                it = make_item(Path(tmp), fmt="REELS", n=1, ext=".mp4")
                approve(it)
                g, http = self._graph(extra=[(match, (400, {"error": {"message": "no", "code": 1}}))])
                at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
                self.assertEqual(queue.publish(it, g, lambda: None, at=at), "failed")
                self.assertEqual((it.result()["failed_step"], it.result()["maybe_live"]), (step, True))
                self.assertEqual(len([c for c in http.calls if c[1].endswith("media_publish")]), 1)

    def test_failure_is_recorded_not_retried(self):
        it = make_item(self.tmp)
        approve(it)
        g, http = self._graph(extra=[(lambda m, u, d: "content_publishing_limit" in u,
                                      (200, {"data": [{"quota_usage": 50, "config": {"quota_total": 50}}]}))])
        at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: None, at=at), "failed")
        self.assertIn("limit", it.result()["error"])
        self.assertEqual(queue.publish(it, g, lambda: None, at=at), "failed")
        self.assertFalse(any(c[1].endswith("media_publish") for c in http.calls))


    def _host(self):
        class Host:
            def __init__(self):
                self.cleaned = False

            def upload(self, path, alt=""):
                return f"https://cdn.shopify.com/{Path(path).name}"

            def cleanup(self):
                self.cleaned = True
                return ["gid://1", "gid://2"]
        return Host()

    def test_fetch_failure_is_retried(self):
        it = make_item(self.tmp)
        approve(it)
        tries = {"n": 0}

        def flaky(m, u, d):
            tries["n"] += 1
            if tries["n"] <= 2:
                return 400, {"error": {"message": "The media could not be fetched from this URI", "code": 9004,
                                       "error_subcode": 2207052}}
            return 200, {"id": "child"}

        g, http = self._graph(extra=[(lambda m, u, d: m == "POST" and u.endswith("/1784/media")
                                      and b"is_carousel_item" in d, flaky)])
        at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: self._host(), at=at), "published")
        self.assertEqual(tries["n"], 4)  # two fails, then both slides

    def test_failed_publish_removes_hosted_slides(self):
        it = make_item(self.tmp)
        approve(it)
        never = (400, {"error": {"message": "could not be fetched", "code": 9004, "error_subcode": 2207052}})
        g, http = self._graph(extra=[(lambda m, u, d: m == "POST" and u.endswith("/1784/media"), never)])
        host = self._host()
        at = dt.datetime(2026, 12, 2, 1, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: host, at=at), "failed")
        self.assertTrue(host.cleaned)
        self.assertEqual(it.result()["hosted_files_deleted"], ["gid://1", "gid://2"])
        self.assertEqual(len([c for c in http.calls if c[1].endswith("/1784/media")]), 4)  # 1 try + 3 retries


class ShopifyHostTest(unittest.TestCase):
    def test_upload_then_cleanup(self):
        from ig.shopify_host import ShopifyHost
        tmp = Path(tempfile.mkdtemp())
        f = tmp / "01.jpg"
        f.write_bytes(b"img")

        def gql(m, u, d):
            q = json.loads(d)["query"]
            if "stagedUploadsCreate" in q:
                return 200, {"data": {"stagedUploadsCreate": {"userErrors": [], "stagedTargets": [
                    {"url": "https://storage.example/up", "resourceUrl": "https://storage.example/r/01.jpg",
                     "parameters": [{"name": "key", "value": "k"}]}]}}}
            if "fileCreate" in q:
                return 200, {"data": {"fileCreate": {"userErrors": [], "files": [{"id": "gid://File/1"}]}}}
            if "fileDelete" in q:
                return 200, {"data": {"fileDelete": {"userErrors": [], "deletedFileIds": ["gid://File/1"]}}}
            return 200, {"data": {"node": {"fileStatus": "READY", "image": {"url": "https://cdn.shopify.com/01.jpg"}}}}

        http = FakeHttp([(lambda m, u, d: "graphql.json" in u, gql),
                         (lambda m, u, d: u == "https://storage.example/up", (204, {}))])
        c = Config(env={"SHOPIFY_STORE": "bwr.myshopify.com", "SHOPIFY_ADMIN_TOKEN": "shpat_x"}, env_file="/nonexistent")
        host = ShopifyHost(c, http=http, sleep=lambda s: None)
        self.assertEqual(host.upload(str(f)), "https://cdn.shopify.com/01.jpg")
        upload = [x for x in http.calls if x[1] == "https://storage.example/up"][0]
        self.assertIn(b'name="key"', upload[2])
        self.assertIn(b"img", upload[2])
        self.assertEqual(host.cleanup(), ["gid://File/1"])

    def test_missing_token_explains(self):
        from ig.shopify_host import ShopifyHost
        with self.assertRaises(SystemExit) as e:
            ShopifyHost(Config(env={}, env_file="/nonexistent"))
        self.assertIn("SHOPIFY_CLIENT_ID", str(e.exception))
        self.assertIn("SHOPIFY_ADMIN_TOKEN", str(e.exception))

    def test_client_credentials_fetch_one_token(self):
        from ig.shopify_host import ShopifyHost
        seen = []

        def oauth(m, u, d):
            seen.append(d)
            return 200, {"access_token": "shpat_fresh", "scope": "write_files,read_files", "expires_in": 86399}

        def gql(m, u, d):
            return 200, {"data": {"fileDelete": {"userErrors": [], "deletedFileIds": ["gid://File/1"]}}}

        http = FakeHttp([(lambda m, u, d: u == "https://badwithoutreason.myshopify.com/admin/oauth/access_token", oauth),
                         (lambda m, u, d: "graphql.json" in u, gql)])
        c = Config(env={"SHOPIFY_STORE": "badwithoutreason", "SHOPIFY_CLIENT_ID": "cid",
                        "SHOPIFY_CLIENT_SECRET": "csecret"}, env_file="/nonexistent")
        host = ShopifyHost(c, http=http, sleep=lambda s: None)
        self.assertEqual(http.calls, [])  # nothing is fetched until the first upload
        host.uploaded = ["gid://File/1"]
        host.cleanup()
        host.uploaded = ["gid://File/1"]
        host.cleanup()
        self.assertEqual(len(seen), 1)  # token reused within the run
        self.assertIn(b"grant_type=client_credentials", seen[0])
        self.assertIn(b"client_secret=csecret", seen[0])
        gql_calls = [x for x in http.calls if "graphql.json" in x[1]]
        self.assertEqual(gql_calls[0][3]["X-Shopify-Access-Token"], "shpat_fresh")
        self.assertIn("shpat_fresh", http.secrets)

    def test_client_credentials_refused_hides_secret(self):
        from ig.shopify_host import ShopifyHost
        http = FakeHttp([(lambda m, u, d: "oauth/access_token" in u,
                          (400, {"error": "invalid_client", "error_description": "bad csecret"}))])
        http.secrets.append("csecret")
        c = Config(env={"SHOPIFY_STORE": "https://badwithoutreason.myshopify.com/", "SHOPIFY_CLIENT_ID": "cid",
                        "SHOPIFY_CLIENT_SECRET": "csecret"}, env_file="/nonexistent")
        host = ShopifyHost(c, http=http, sleep=lambda s: None)
        host.uploaded = ["gid://File/1"]
        with self.assertRaises(ApiError) as e:
            host.cleanup()
        self.assertIn("HTTP 400", str(e.exception))
        self.assertNotIn("csecret", str(e.exception))

    def test_store_forms(self):
        from ig.shopify_host import normalize_store
        for v in ("badwithoutreason", "badwithoutreason.myshopify.com",
                  "https://badwithoutreason.myshopify.com/admin"):
            self.assertEqual(normalize_store(v), "badwithoutreason.myshopify.com")


if __name__ == "__main__":
    unittest.main()


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.mgr = self.tmp / "IG" / "Manager"
        (self.mgr / "Reports" / "raw").mkdir(parents=True)
        (self.mgr / "holds.md").write_text(
            "# Holds\n\n## Open\n\n| # | Question | Blocks | Raised |\n|---|---|---|---|\n"
            "| H1 | **Model release.** OK to post? | 1 Charm'd, 2 Bone ring, 9 you & who | 2026-10-12 |\n"
            "| H2 | **The store.** OK? | same as H1 | 2026-10-12 |\n"
            "| H5 | **Stamp.** Gold-plated? | 6 Molten | 2026-10-12 |\n\n## Answered\n\n| # | Q | A | D |\n")
        self.posts = self.tmp / "Posts"
        for name, n in (("01 Charmd", 2), ("06 Molten", 1), ("09 You and who", 1)):
            d = self.posts / "2026-11-13" / name
            (d / "originals").mkdir(parents=True)
            for i in range(n):
                (d / f"0{i + 1}_x.jpg").write_bytes(b"not really a jpeg")
            (d / "originals" / "01_IMG.jpg").write_bytes(b"gps!")
            (d / "caption.txt").write_text(f"{name}. </script><b>x</b>")

    def test_reel_draft_and_lone_video_read_as_reels(self):
        from ig import dashboard
        batch = self.posts / "2026-11-29"
        grip = batch / "04 Grip release"; grip.mkdir(parents=True)
        for i in range(8):
            (grip / f"0{i + 1}_x.jpg").write_bytes(b"frame")
        (grip / "cover.jpg").write_bytes(b"cover")
        (grip / "reel_draft.mp4").write_bytes(b"video")
        solo = batch / "05 Solo"; solo.mkdir()
        (solo / "clip.mov").write_bytes(b"video")
        two = batch / "06 Two clips"; two.mkdir()
        (two / "01_x.jpg").write_bytes(b"frame")
        for n in ("a.mp4", "b.mp4"):
            (two / n).write_bytes(b"video")
        got = {p["name"]: (p["format"], p["slides"]) for p in dashboard.load_built_posts(self.posts, [], set())}
        self.assertEqual(got["Grip release"], ("REELS", ["reel_draft.mp4"]))
        self.assertEqual(got["Solo"], ("REELS", ["clip.mov"]))
        self.assertEqual(got["Two clips"][0], "IMAGE")  # two videos and no reel name: not guessed

    def test_new_batch_with_loose_files_shows_each_as_a_post(self):
        from ig import dashboard
        new = self.posts / "2026-12-2"; new.mkdir(parents=True)
        (new / "BoneChokerBTS.mp4").write_bytes(b"video")
        (new / ".DS_Store").write_bytes(b"x")
        (self.posts / "Archive" / "2026-11-13").mkdir(parents=True)
        got = dashboard.load_built_posts(self.posts, [], set())
        raw = [p for p in got if p["stage"] == "loose"]
        self.assertEqual([(p["batch"], p["name"], p["format"]) for p in raw], [("2026-12-2", "BoneChokerBTS", "REELS")])
        self.assertEqual(got[0]["batch"], "2026-12-2")  # newest batch first, by date not by spelling
        self.assertEqual(dashboard._batch_date("2026-12-2").isoformat(), "2026-12-02")
        self.assertIsNone(dashboard._batch_date("Archive"))
        # videos pass the video check (Quick Look makes the still); originals never do
        self.assertTrue(dashboard._safe_source(new / "BoneChokerBTS.mp4", dashboard.VIDEO_EXT))
        (new / "originals").mkdir(); (new / "originals" / "a.mov").write_bytes(b"v")
        self.assertFalse(dashboard._safe_source(new / "originals" / "a.mov", dashboard.VIDEO_EXT))

    def test_queued_loose_file_is_not_shown_as_built(self):
        from ig import dashboard
        new = self.posts / "2026-12-14"; new.mkdir(parents=True)
        (new / "GlassGrip_ig.mp4").write_bytes(b"video")
        (new / "Other.mp4").write_bytes(b"video")
        got = dashboard.load_built_posts(self.posts, [], {str(new / "GlassGrip_ig.mp4")})
        self.assertEqual([p["name"] for p in got if p["stage"] == "loose"], ["Other"])

    def test_video_frame_uses_cover_offset(self):
        import shutil, subprocess, tempfile
        from ig import dashboard
        if not shutil.which("ffmpeg"):
            self.skipTest("no ffmpeg")
        with tempfile.TemporaryDirectory() as tmp:
            vid = Path(tmp) / "clip.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=64x64:d=2", "-y", str(vid)], check=True)
            uri = dashboard.video_frame_uri(vid, 1500)
            if uri is None:  # no image tool (Pillow or sips) to make the preview
                self.skipTest("no image tool")
            self.assertTrue(uri.startswith("data:image/jpeg;base64,"))
            self.assertIsNone(dashboard.video_frame_uri(Path(tmp) / "originals" / "x.mp4", 0))

    def test_holds_match_posts(self):
        from ig import dashboard
        holds = dashboard.load_holds(self.mgr / "holds.md")
        self.assertEqual([h["id"] for h in holds], ["H1", "H2", "H5"])
        self.assertEqual(dashboard.holds_for(dashboard._key("01 Charmd"), holds), ["H1", "H2"])
        self.assertEqual(dashboard.holds_for(dashboard._key("09 You and who"), holds), ["H1", "H2"])
        self.assertEqual(dashboard.holds_for(dashboard._key("06 Molten"), holds), ["H5"])

    def test_build_reads_reports_skips_originals_and_escapes(self):
        from ig import dashboard
        raw = self.mgr / "Reports" / "raw"
        for w, followers, reach in ((47, 920, 800), (48, 932, 1065)):
            (raw / f"2026-W{w}.json").write_text(json.dumps({
                "week": f"2026-W{w}", "since": "2026-11-23T00:00:00+00:00", "until": "2026-11-30T00:00:00+00:00",
                "pulled_at": f"2026-11-{20 + w - 47}T00:00:00+00:00",
                "account": {"username": "badwithoutreason", "followers_count": followers, "media_count": 46},
                "account_insights": {"reach": reach, "views": [10, 20],
                                     "follows_and_unfollows_split": {"FOLLOWER": 9, "NON_FOLLOWER": 3}},
                "media": [{"id": "m1", "timestamp": "2026-11-24T23:00:00+0000", "media_product_type": "REELS",
                           "caption_first_line": "Grip.", "metrics": {"reach": reach, "saved": 5,
                                                                      "ig_reels_avg_watch_time": 4200}}],
                "errors": []}))
        seen = []
        orig = dashboard.preview_data_uri
        dashboard.preview_data_uri = lambda p, px=540: seen.append(Path(p)) or orig(p, px)
        try:
            data = dashboard.build_data(self.mgr, self.posts,
                                        now=dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc))
            in_progress = dashboard.build_data(self.mgr, self.posts,
                                               now=dt.datetime(2026, 11, 28, tzinfo=dt.timezone.utc))
        finally:
            dashboard.preview_data_uri = orig
        self.assertFalse(any("originals" in p.parts for p in seen))
        self.assertEqual([w["followers"] for w in data["weeks"]], [920, 932])
        self.assertEqual(in_progress["weeks"], [])  # a week that isn't over yet is left out
        self.assertEqual(data["weeks"][-1]["views"], 30)
        self.assertEqual((data["weeks"][-1]["follows"], data["weeks"][-1]["unfollows"]), (9, 3))
        self.assertEqual(len(data["posts"]), 1)  # same post in two pulls: the later pull wins
        self.assertEqual((data["posts"][0]["reach"], data["posts"][0]["avg_watch_s"]), (1065, 4.2))
        self.assertEqual([b["name"] for b in data["built"]], ["Charmd", "Molten", "You and who"])
        self.assertEqual(data["built"][0]["format"], "CAROUSEL")
        html = dashboard.render(data)
        self.assertNotIn("</script><b>", html)
        self.assertNotIn("/*__DATA__*/", html)

    def test_refuses_originals(self):
        from ig import dashboard
        p = self.posts / "2026-11-13" / "01 Charmd" / "originals" / "01_IMG.jpg"
        self.assertIsNone(dashboard.preview_data_uri(p))

    def test_queued_post_leaves_up_next(self):
        from ig import dashboard
        folder = self.posts / "2026-11-13" / "06 Molten"
        q = self.mgr / "Queue" / "2026-11-13-06-molten"
        q.mkdir(parents=True)
        (q / "item.json").write_text(json.dumps({"format": "IMAGE", "files": [str(folder / "01_x.jpg")],
                                                 "caption": "Molten.", "publish_at": "2026-12-02T19:00:00-05:00",
                                                 "review": "Instagram/Reviews/2026-11-28"}))
        data = dashboard.build_data(self.mgr, self.posts)
        self.assertEqual(data["queue"][0]["state"], "waiting for approval")
        self.assertNotIn("Molten", [b["name"] for b in data["built"]])


class StoriesTest(unittest.TestCase):
    def test_capture_and_throttle(self):
        rules = [
            (lambda m, u, d: "/1784/stories" in u, (200, {"data": [{"id": "s1", "timestamp": "2026-11-28T10:00:00+0000"}]})),
            (lambda m, u, d: "/s1/insights" in u and "navigation" in u, (200, {"data": [{"name": "navigation",
                "total_value": {"value": 50, "breakdowns": [{"dimension_keys": ["story_navigation_action_type"],
                    "results": [{"dimension_values": ["tap_forward"], "value": 40},
                                {"dimension_values": ["tap_exit"], "value": 10}]}]}}]})),
            (lambda m, u, d: "/s1/insights" in u, (200, {"data": [{"name": "reach", "values": [{"value": 77}]}]})),
        ]
        tmp = Path(tempfile.mkdtemp())
        g = Graph(cfg(tmp), http=FakeHttp(rules))
        now = dt.datetime(2026, 11, 28, 12, tzinfo=dt.timezone.utc)
        self.assertEqual(insights.capture_stories(g, tmp, min_interval_s=3600, now=now), 1)
        saved = json.loads((tmp / "Reports/raw/stories/s1.json").read_text())
        self.assertEqual(saved["metrics"]["reach"], 77)
        self.assertEqual(saved["navigation"], {"tap_forward": 40, "tap_exit": 10})
        later = now + dt.timedelta(minutes=10)
        self.assertIsNone(insights.capture_stories(g, tmp, min_interval_s=3600, now=later))


class AuditTest(unittest.TestCase):
    def test_save_audit_pulls_insights_and_dashboard_scores_against_median(self):
        from ig import dashboard
        now = dt.datetime(2026, 12, 6, 20, 0, tzinfo=dt.timezone.utc)
        posts = [("a", "REELS", 400, 12, 6, "2026-11-20T20:00:00+0000"),
                 ("b", "IMAGE", 100, 0, 0, "2026-11-18T20:00:00+0000"),
                 ("c", "IMAGE", 90, 0, 0, "2026-11-16T20:00:00+0000"),
                 ("d", "IMAGE", 110, 0, 0, "2026-11-14T20:00:00+0000"),
                 ("e", "CAROUSEL_ALBUM", 200, 1, 9, "2026-11-12T20:00:00+0000"),
                 ("f", "IMAGE", 5000, 0, 0, "2026-12-06T18:00:00+0000")]  # 2 h old: not in the baseline
        media = [{"id": i, "media_type": "VIDEO" if t == "REELS" else t, "timestamp": ts,
                  "media_product_type": "REELS" if t == "REELS" else "FEED",
                  "permalink": f"https://www.instagram.com/p/{i}/", "caption": f"Post {i}\nmore"}
                 for i, t, _, _, _, ts in posts]
        by_id = {i: (reach, shares, saved) for i, _, reach, shares, saved, _ in posts}

        def insights_for(m, u, d):
            mid = u.split("/insights")[0].rsplit("/", 1)[-1]
            reach, shares, saved = by_id[mid]
            return (200, {"data": [{"name": "reach", "values": [{"value": reach}]},
                                   {"name": "shares", "values": [{"value": shares}]},
                                   {"name": "saved", "values": [{"value": saved}]}]})
        rules = [
            (lambda m, u, d: "/1784/media?" in u, (200, {"data": media})),
            (lambda m, u, d: "/insights" in u, insights_for),
        ]
        tmp = Path(tempfile.mkdtemp())
        g = Graph(cfg(tmp), http=FakeHttp(rules))
        n, errors = insights.save_audit(g, tmp, limit=10)
        self.assertEqual((n, errors), (6, []))
        saved = json.loads((tmp / "Reports/raw/audit/audit.json").read_text())
        self.assertEqual(saved["media"][0]["caption_first_line"], "Post a")

        a = dashboard.build_audit(tmp / "Reports/raw", [], now)
        self.assertEqual(a["source"], "audit")
        self.assertEqual(a["baseline_n"], 5)
        self.assertEqual(a["median_reach"], 110)          # f is too new to count
        top = a["posts"][0]
        self.assertEqual(top["id"], "f")
        self.assertTrue(top["settling"])
        reel = next(r for r in a["posts"] if r["id"] == "a")
        self.assertEqual(reel["multiple"], 3.6)
        self.assertEqual((reel["sends_per100"], reel["saves_per100"]), (3.0, 1.5))
        self.assertTrue(any("Post a" in t for t in a["more"]))
        self.assertTrue(any("no sends and no saves" in t for t in a["stop"]))
        photos = next(f for f in a["formats"] if f["type"] == "IMAGE")
        self.assertEqual(photos["n"], 3)

    def test_audit_falls_back_to_weekly_posts_and_needs_enough_posts_for_notes(self):
        from ig import dashboard
        now = dt.datetime(2026, 12, 6, tzinfo=dt.timezone.utc)
        posts = [{"id": "x", "timestamp": "2026-11-01T00:00:00+0000", "type": "IMAGE", "reach": 50,
                  "shares": 1, "saved": 0, "caption": "x", "pulled_at": "2026-11-08T00:00:00+00:00"}]
        a = dashboard.build_audit(Path(tempfile.mkdtemp()), posts, now)
        self.assertEqual((a["source"], a["scored"], a["more"], a["stop"]), ("weekly pulls", 1, [], []))
        self.assertEqual(a["posts"][0]["multiple"], 1.0)


class ScorecardTest(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 29, 12, tzinfo=dt.timezone.utc)  # Tuesday of W53

    def setUp(self):
        self.mgr = Path(tempfile.mkdtemp())
        self.raw = self.mgr / "Reports" / "raw"
        (self.raw / "audit").mkdir(parents=True)

    def week(self, n, posts=1, follows=5, unfollows=2, **insights):
        start = dt.datetime.fromisocalendar(2026, n, 1).replace(tzinfo=dt.timezone.utc)
        ai = {"reach": 100, "views": 1000, "profile_views": 50, "website_clicks": 4, "total_interactions": 9,
              "follows_and_unfollows_split": {"FOLLOWER": follows, "NON_FOLLOWER": unfollows}, **insights}
        (self.raw / f"2026-W{n}.json").write_text(json.dumps({
            "week": f"2026-W{n}", "since": start.isoformat(), "until": (start + dt.timedelta(days=7)).isoformat(),
            "account": {"followers_count": 900 + n}, "account_insights": ai, "media": [{}] * posts, "errors": []}))

    def item(self, name, when, caption="Skull Rose.", review="Instagram/Reviews/x", result=None, approved=None):
        folder = self.mgr / "Queue" / name
        folder.mkdir(parents=True)
        f = self.mgr / f"{name}.jpg"
        f.write_bytes(b"x")
        (folder / "item.json").write_text(json.dumps({"format": "IMAGE", "files": [str(f)], "caption": caption,
                                                      "publish_at": when, "review": review}))
        if result:
            (folder / "result.json").write_text(json.dumps(result))
        it = queue.Item(folder)
        if approved:
            it.approval_path.write_text(json.dumps({"fingerprint": it.fingerprint(), "approved_at": approved}))
        return it

    def build(self):
        from ig import scorecard
        return scorecard.build(self.mgr, now=self.NOW)

    def test_compares_two_four_week_windows(self):
        for n in range(45, 54):  # W53 isn't over: it must not count
            self.week(n, posts=0 if n < 49 else 2 if n == 51 else 1)
        c = self.build()
        now, before = c["growth"]["now"], c["growth"]["before"]
        self.assertEqual(now["weeks"], ["2026-W49", "2026-W50", "2026-W51", "2026-W52"])
        self.assertEqual(before["weeks"][0], "2026-W45")
        self.assertTrue(c["comparable"])
        self.assertEqual((now["posts"], before["posts"]), (5, 0))
        self.assertEqual((now["net_follows"], c["net_follows_per_week"]), (12, 3.0))
        self.assertEqual(now["follows_per_100_profile_visits"], 10.0)
        self.assertEqual(c["process"]["weeks_floor_met"], 1)
        self.assertEqual(c["followers"], 952)

    def test_missing_weeks_are_named_and_unknown_is_not_zero(self):
        self.week(52)
        c = self.build()
        self.assertFalse(c["comparable"])
        self.assertEqual(c["growth"]["now"]["missing_weeks"], ["2026-W49", "2026-W50", "2026-W51"])
        self.assertIsNone(c["growth"]["before"]["posts"])
        self.assertIsNone(c["net_follows_per_week"])
        self.assertIsNone(c["growth"]["now"]["store_orders"])

    def test_a_failed_pull_makes_the_total_unknown_not_smaller(self):
        for n in range(45, 53):
            self.week(n, posts=2, **({"views": None} if n == 50 else {}))
        p = self.raw / "2026-W51.json"
        p.write_text(json.dumps({**json.loads(p.read_text()), "media": [],
                                 "errors": [{"what": "media list", "error": "timeout"}]}))
        (self.raw / "shopify.json").write_text(json.dumps({"weekly": [
            {"week_start": d, "sessions": 5, "orders": 0, "revenue": 0}
            for d in ("2026-11-30", "2026-12-07", "2026-12-14", "2026-12-21")]}))
        c = self.build()
        now = c["growth"]["now"]
        self.assertEqual(now["incomplete"], {"posts": ["2026-W51"], "views": ["2026-W50"]})
        self.assertIsNone(now["posts"])
        self.assertIsNone(now["views"])
        self.assertEqual(now["net_follows"], 12)  # complete numbers still count
        self.assertFalse(c["comparable"])
        self.assertEqual((c["process"]["weeks_floor_met"], c["process"]["weeks_counted"]), (3, 3))
        self.assertEqual((now["store_sessions"], now["store_orders"]), (20, 0))

    def test_formats_and_gaps_use_only_posts_in_the_window(self):
        def m(i, when, kind, reach, shares=0):
            return {"id": str(i), "timestamp": when, "media_product_type": kind, "media_type": "IMAGE",
                    "caption_first_line": "x", "metrics": {"reach": reach, "shares": shares, "saved": 0}}
        (self.raw / "audit" / "audit.json").write_text(json.dumps({"pulled_at": "2026-12-29", "media": [
            m(1, "2026-12-10T00:00:00+0000", "REELS", 300, 3), m(2, "2026-12-17T00:00:00+0000", "REELS", 380),
            m(3, "2026-12-20T00:00:00+0000", "FEED", 80), m(4, "2026-12-28T15:00:00+0000", "REELS", 999)]}))
        c = self.build()
        self.assertEqual([(f["type"], f["posts"], f["median_reach"], f["sends"]) for f in c["formats"]],
                         [("IMAGE", 1, 80, 0), ("REELS", 2, 340, 3)])
        self.assertEqual(c["process"]["longest_gap_days"], 10.0)  # window opens Nov 30, first post Dec 10

    def test_process_facts_from_the_queue(self):
        live = {"status": "published", "published_at": "2026-12-10T00:30:00+0000", "permalink": "https://x"}
        self.item("a", "2026-12-09T19:00:00-05:00", caption="[no caption yet]", review="no Brand QA run", result=live,
                  approved="2026-12-08T00:00:00+00:00")
        self.item("b", "2026-12-15T19:00:00-05:00", result={"status": "failed", "error": "HTTP 400"})
        (self.mgr / "Queue" / "a" / "result.failed-20261209.json").write_text('{"failed_step": "processing"}')
        self.item("c", "2027-01-02T19:00:00-05:00", approved="2026-12-28T00:00:00+00:00")
        self.item("d", "2027-01-05T19:00:00-05:00")
        before = {p: p.read_bytes() for p in (self.mgr / "Queue").rglob("*.json")}
        p = self.build()["process"]
        self.assertEqual((p["queued_posts_due"], p["queued_posts_published"]), (2, 1))
        self.assertEqual(p["not_published"][0]["error"], "HTTP 400")
        self.assertEqual(p["hours_late"], {"a": 0.5})
        self.assertEqual((p["failed_attempts"], p["upload_retries"]), ({"a": ["processing"]}, {}))
        self.assertEqual(p["approval_lead_hours"], {"a": 48.0})
        self.assertEqual(p["no_brand_qa"], ["a"])
        self.assertEqual(p["placeholder_captions"][0]["id"], "a")
        self.assertEqual(p["runway"]["approved"], ["c"])
        self.assertEqual(p["runway"]["not_approved"], [{"id": "d", "state": "waiting for approval"}])
        self.assertEqual(before, {p: p.read_bytes() for p in (self.mgr / "Queue").rglob("*.json")})

    def test_placeholder_caption_cant_be_queued_but_empty_and_925_can(self):
        for i, (caption, ok) in enumerate((("[no caption yet]", False), ("", True),
                                           ("Skull Rose Ring in [925] Sterling Silver", True))):
            it = self.item(f"p{i}", "2027-01-02T19:00:00-05:00", caption=caption)
            self.assertEqual(it.validate() == [], ok, caption)
        it.data["caption"] = "[no caption yet]"
        it.write_result(status="published")
        self.assertEqual(it.validate(), [])  # already live: the dashboard shouldn't call it invalid

    def test_write_names_the_file_after_the_last_finished_week(self):
        from ig import scorecard
        path, _ = scorecard.write(self.mgr, now=self.NOW)
        self.assertEqual(path, self.raw / "scorecard" / "2026-W52.json")


class GridTest(unittest.TestCase):
    def test_save_grid_downloads_covers_once_and_dashboard_reads_it(self):
        from ig import dashboard
        rules = [
            (lambda m, u, d: "/1784/media?" in u, (200, {"data": [
                {"id": "p1", "media_type": "IMAGE", "media_url": "https://cdn.example/p1.jpg", "permalink": "https://www.instagram.com/p/a/",
                 "timestamp": "2026-02-14T20:00:00+0000", "like_count": 41, "caption": "Old post"},
                {"id": "p2", "media_type": "VIDEO", "media_product_type": "REELS", "thumbnail_url": "https://cdn.example/p2.jpg",
                 "media_url": "https://cdn.example/p2.mp4", "timestamp": "2026-02-01T20:00:00+0000"}]})),
            (lambda m, u, d: u.startswith("https://cdn.example/"), (200, "img")),
        ]
        tmp = Path(tempfile.mkdtemp())
        http = FakeHttp(rules)
        g = Graph(cfg(tmp), http=http)
        n, errors = insights.save_grid(g, tmp, limit=10)
        self.assertEqual((n, errors), (2, []))
        fetched = [c[1] for c in http.calls if c[1].startswith("https://cdn.example/")]
        self.assertEqual(fetched, ["https://cdn.example/p1.jpg", "https://cdn.example/p2.jpg"])  # Reel: its cover
        saved = json.loads((tmp / "Reports/raw/grid/grid.json").read_text())
        self.assertNotIn("media_url", json.dumps(saved))  # signed links expire; not kept
        insights.save_grid(g, tmp, limit=10)
        self.assertEqual(len([c for c in http.calls if c[1].startswith("https://cdn.example/")]), 2)  # not re-downloaded
        grid = dashboard.load_grid(tmp / "Reports/raw/grid")
        self.assertEqual([m["type"] for m in grid["media"]], ["IMAGE", "REELS"])
        self.assertEqual(grid["media"][0]["likes"], 41)


def jpeg_bytes(w=1080, h=1920, exif=False):
    """The markers of a JPEG: enough for the queue's size and metadata check."""
    out = b"\xff\xd8"
    if exif:
        body = b"Exif\x00\x00" + b"\x00" * 10
        out += b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body
    sof = b"\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big") + b"\x03" + b"\x01\x22\x00\x02\x11\x01\x03\x11\x01"
    out += b"\xff\xc0" + (len(sof) + 2).to_bytes(2, "big") + sof
    sos = b"\x03\x01\x00\x02\x11\x03\x11\x00\x3f\x00"
    out += b"\xff\xda" + (len(sos) + 2).to_bytes(2, "big") + sos + b"\x12\x34\xff\x00\x56" + b"\xff\xd9"
    return out


def make_story(root, name="story.jpg", data=None, **fields):
    folder = root / "Queue" / "2026-11-30-s1-dm-for-customs"
    folder.mkdir(parents=True)
    f = root / name
    f.write_bytes(data if data is not None else jpeg_bytes())
    item = {"format": "STORIES", "files": [str(f)], "caption": "", "story_text": "DM for customs",
            "publish_at": "2026-12-01T18:00:00-05:00", "review": "Instagram/Reviews/2026-11-29"}
    item.update(fields)
    (folder / "item.json").write_text(json.dumps(item))
    return queue.Item(folder)


class StoryQueueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_jpeg_info(self):
        f = self.tmp / "a.jpg"
        f.write_bytes(jpeg_bytes(1080, 1350, exif=True))
        self.assertEqual(queue.jpeg_info(f), (1080, 1350, True))
        f.write_bytes(b"GIF89a")
        with self.assertRaises(ValueError):
            queue.jpeg_info(f)

    def test_valid_story(self):
        self.assertEqual(make_story(self.tmp).validate(), [])

    def test_caption_missing_is_fine_for_stories(self):
        it = make_story(self.tmp)
        del it.data["caption"]
        self.assertEqual(it.validate(), [])

    def test_story_problems(self):
        it = make_story(self.tmp, data=jpeg_bytes(1080, 1350, exif=True), caption="DM for customs",
                        collaborators=["someone"])
        problems = " ".join(it.validate())
        for words in ("1080x1920", "EXIF", "no caption", "collaborators"):
            self.assertIn(words, problems)

    def test_story_takes_one_file(self):
        it = make_story(self.tmp)
        it.data["files"] = it.data["files"] * 2
        self.assertIn("one .jpg", " ".join(it.validate()))
        it.data["files"] = [str(self.tmp / "originals" / "x.jpg")]
        self.assertIn("originals", " ".join(it.validate()))

    def test_approve_shows_the_words_in_the_frame(self):
        import os
        it = make_story(self.tmp)
        out = io.StringIO()
        saved = {k: os.environ.pop(k) for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT") if k in os.environ}
        try:
            self.assertTrue(queue.approve(it, stdin=TTY(), out=out, ask=lambda _: it.id))
        finally:
            os.environ.update(saved)
        self.assertIn("DM for customs", out.getvalue())
        self.assertIn("no caption", out.getvalue())
        self.assertEqual(it.state(dt.datetime(2026, 12, 2, 0, tzinfo=dt.timezone.utc)), "due")

    def test_still_refused_inside_claude(self):
        import os
        it = make_story(self.tmp)
        os.environ["CLAUDE_CODE_ENTRYPOINT"] = "cli"
        try:
            with self.assertRaises(SystemExit):
                queue.approve(it, stdin=TTY(), out=io.StringIO(), ask=lambda _: it.id)
        finally:
            del os.environ["CLAUDE_CODE_ENTRYPOINT"]
        self.assertIsNone(it.approval())

    def _graph(self):
        return QueueTest._graph(self)

    def test_unapproved_story_never_publishes(self):
        it = make_story(self.tmp)
        g, http = self._graph()
        self.assertEqual(queue.publish(it, g, lambda: None, at=dt.datetime(2026, 12, 2, 0, tzinfo=dt.timezone.utc)),
                         "waiting for approval")
        self.assertEqual(http.calls, [])

    def test_publish_photo_story(self):
        it = make_story(self.tmp)
        approve(it)

        class Host:
            cleaned = False

            def upload(self, path, alt=""):
                return "https://cdn.shopify.com/story.jpg"

            def cleanup(self):
                Host.cleaned = True
                return ["gid://1"]

        g, http = self._graph()
        log = self.tmp / "posted.md"
        at = dt.datetime(2026, 12, 2, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: Host(), posted_log=log, at=at), "published")
        create = [c for c in http.calls if c[0] == "POST" and c[1].endswith("/1784/media")]
        self.assertEqual(len(create), 1)
        body = create[0][2].decode()
        self.assertIn("media_type=STORIES", body)
        self.assertIn("image_url=https%3A%2F%2Fcdn.shopify.com%2Fstory.jpg", body)
        self.assertNotIn("caption", body)
        self.assertTrue(Host.cleaned)
        self.assertIn("| STORIES |", log.read_text())
        self.assertIn("[story] DM for customs", log.read_text())

    def test_publish_video_story_uploads_from_the_mac(self):
        it = make_story(self.tmp, name="story.mp4", data=b"mp4bytes", story_text="")
        approve(it)
        g, http = self._graph()
        at = dt.datetime(2026, 12, 2, 0, tzinfo=dt.timezone.utc)
        self.assertEqual(queue.publish(it, g, lambda: self.fail("no hosting for video"), at=at), "published")
        body = [c for c in http.calls if c[0] == "POST" and c[1].endswith("/1784/media")][0][2].decode()
        self.assertIn("media_type=STORIES", body)
        self.assertIn("upload_type=resumable", body)
        up = [c for c in http.calls if "rupload" in c[1]][0]
        self.assertEqual(up[3]["Authorization"], f"OAuth {TOKEN}")
        self.assertEqual(up[2], b"mp4bytes")

    def test_dashboard_shows_story_words(self):
        from ig import dashboard
        mgr = self.tmp
        make_story(mgr)
        rows = dashboard.load_queue(mgr / "Queue")
        self.assertEqual((rows[0]["format"], rows[0]["caption"], rows[0]["state"]),
                         ("STORIES", "DM for customs", "waiting for approval"))
