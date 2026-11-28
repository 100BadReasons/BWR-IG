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
