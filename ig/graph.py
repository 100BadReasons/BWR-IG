"""Instagram Graph API calls: read-only insights, and the publishing primitives.

Publishing functions here do the API steps only. Whether a post is allowed to go up is decided in
queue.py (human approval + fingerprint), never here.
"""
import json
import os
import time

from .http import ApiError, Http, redact

GRAPH = "https://graph.facebook.com"
# "The media could not be fetched from this URI": Instagram's crawler sometimes can't read a URL that
# was made public seconds earlier (a fresh Shopify Files upload). It clears on its own, so wait and retry.
FETCH_FAILED = 2207052
FETCH_RETRY_WAITS = (15, 30, 60)
# A video upload Instagram refuses or drops is tried again after these waits, each time in a new container.
UPLOAD_RETRY_WAITS = (30, 90)
# An upload can report an error although Instagram got the whole video (seen 2026-12-28), so give the
# container this long to finish before giving up on it.
UPLOAD_CHECK_S = 180

# Metrics tried per media type. Unsupported ones are dropped one by one, not fatal.
MEDIA_METRICS = {
    "FEED": ["reach", "views", "likes", "comments", "saved", "shares", "total_interactions",
             "profile_visits", "follows"],
    "REELS": ["reach", "views", "likes", "comments", "saved", "shares", "total_interactions",
              "ig_reels_avg_watch_time"],
    "STORY": ["reach", "views", "replies", "shares", "total_interactions", "follows", "profile_visits"],
}


# The share of a Reel's views that left in the first 3 seconds: how well the opening works. Meta calls it an
# estimate still in development, so it's asked for on its own and can't take the other numbers down with it.
SKIP_RATE = "reels_skip_rate"


class Graph:
    skip_rate_ok = True

    def __init__(self, config, http=None, sleep=time.sleep):
        self.cfg = config
        self.http = http or Http(secrets=config.secrets())
        self.sleep = sleep

    # -- plumbing -----------------------------------------------------------------------------
    def _url(self, path):
        return f"{GRAPH}/{self.cfg.graph_version}/{path.lstrip('/')}"

    def get(self, path, **params):
        params["access_token"] = self.cfg.token
        return self.http.request("GET", self._url(path), params=params)

    def post(self, path, **data):
        data["access_token"] = self.cfg.token
        return self.http.request("POST", self._url(path), data=data)

    def paged(self, path, limit_pages=20, **params):
        page = self.get(path, **params)
        pages = 0
        while True:
            yield from page.get("data", [])
            nxt = page.get("paging", {}).get("next")
            pages += 1
            if not nxt or pages >= limit_pages:
                return
            # `next` already carries the token; fetch it as-is
            page = self.http.request("GET", nxt)

    # -- read ---------------------------------------------------------------------------------
    def account(self):
        return self.get(self.cfg.ig_user_id, fields="id,username,name,biography,website,followers_count,follows_count,media_count")

    def media_between(self, since, until):
        """Media posted between two unix timestamps, newest first."""
        fields = "id,caption,media_type,media_product_type,permalink,timestamp"
        return list(self.paged(f"{self.cfg.ig_user_id}/media", fields=fields, since=since, until=until, limit=50))

    def recent_media(self, limit=60):
        """The newest posts on the grid, newest first, with the links to their images."""
        fields = ("id,caption,media_type,media_product_type,permalink,timestamp,media_url,thumbnail_url,"
                  "like_count,comments_count")
        out = []
        for m in self.paged(f"{self.cfg.ig_user_id}/media", fields=fields, limit=min(limit, 50),
                            limit_pages=max(1, -(-limit // 50))):
            out.append(m)
            if len(out) >= limit:
                break
        return out

    def media_insights(self, media):
        result, unsupported = self._media_insights(media)
        if media.get("media_product_type") == "REELS":
            if self.skip_rate_ok:
                try:
                    result.update(_values(self.get(f"{media['id']}/insights", metric=SKIP_RATE)))
                except ApiError as e:
                    if e.code == 100:  # this API version or account doesn't have it: don't ask for every Reel
                        self.skip_rate_ok = False
            if SKIP_RATE not in result:
                unsupported.append(SKIP_RATE)
        return result, unsupported

    def _media_insights(self, media):
        product = media.get("media_product_type") or "FEED"
        wanted = list(MEDIA_METRICS.get(product, MEDIA_METRICS["FEED"]))
        result, unsupported = {}, []
        while wanted:
            try:
                data = self.get(f"{media['id']}/insights", metric=",".join(wanted))
            except ApiError as e:
                if e.code == 100 and len(wanted) > 1:
                    # one metric isn't valid for this media; find it by trying them singly
                    for m in wanted:
                        try:
                            one = self.get(f"{media['id']}/insights", metric=m)
                            result.update(_values(one))
                        except ApiError:
                            unsupported.append(m)
                    return result, unsupported
                if e.code == 100:
                    unsupported.extend(wanted)
                    return result, unsupported
                raise
            result.update(_values(data))
            return result, unsupported
        return result, unsupported

    def account_insights(self, since, until):
        out, errors = {}, {}
        for metric in ("reach", "views", "profile_views", "website_clicks", "accounts_engaged",
                       "total_interactions"):
            try:
                data = self.get(f"{self.cfg.ig_user_id}/insights", metric=metric, period="day",
                                metric_type="total_value", since=since, until=until)
                out.update(_values(data))
            except ApiError as e:
                errors[metric] = str(e)
        # follows vs unfollows in the window
        try:
            data = self.get(f"{self.cfg.ig_user_id}/insights", metric="follows_and_unfollows", period="day",
                            metric_type="total_value", breakdown="follow_type", since=since, until=until)
            out.update(_values(data))
            split = _breakdown(data).get("follows_and_unfollows")
            if split:
                out["follows_and_unfollows_split"] = split
        except ApiError as e:
            errors["follows_and_unfollows"] = str(e)
        return out, errors

    def follower_demographics(self):
        """Followers by age, gender and city. Instagram only gives this above 100 followers."""
        out, errors = {}, {}
        for dim in ("age", "gender", "city"):
            try:
                try:
                    data = self.get(f"{self.cfg.ig_user_id}/insights", metric="follower_demographics",
                                    period="lifetime", metric_type="total_value", breakdown=dim,
                                    timeframe="this_month")
                except ApiError as e:
                    if e.code != 100:
                        raise
                    data = self.get(f"{self.cfg.ig_user_id}/insights", metric="follower_demographics",
                                    period="lifetime", metric_type="total_value", breakdown=dim)
                out[dim] = _breakdown(data).get("follower_demographics") or {}
            except ApiError as e:
                errors[dim] = str(e)
        return out, errors

    def live_stories(self):
        """Stories up right now. Instagram drops a story's insights 24 h after it goes up."""
        fields = "id,media_type,media_product_type,permalink,timestamp"
        return list(self.paged(f"{self.cfg.ig_user_id}/stories", fields=fields, limit_pages=3))

    def story_navigation(self, story_id):
        """Taps forward, taps back, exits and swipes away for one story."""
        data = self.get(f"{story_id}/insights", metric="navigation", breakdown="story_navigation_action_type")
        return _breakdown(data).get("navigation") or {}

    def publishing_limit(self):
        data = self.get(f"{self.cfg.ig_user_id}/content_publishing_limit", fields="quota_usage,config")
        rows = data.get("data") or [{}]
        return rows[0]

    # -- publish primitives -------------------------------------------------------------------
    def image_container(self, image_url, caption=None, carousel_item=False, alt_text=None):
        data = {"image_url": image_url}
        if carousel_item:
            data["is_carousel_item"] = "true"
        elif caption is not None:
            data["caption"] = caption
        if alt_text:
            data["alt_text"] = alt_text
        return self._url_container(**data)

    def _url_container(self, **data):
        """Create a container from a public image URL, waiting out a failed fetch a few times."""
        for wait in FETCH_RETRY_WAITS + (None,):
            try:
                return self.post(f"{self.cfg.ig_user_id}/media", **data)["id"]
            except ApiError as e:
                if e.subcode != FETCH_FAILED or wait is None:
                    raise
                self.sleep(wait)

    def carousel_container(self, children, caption, collaborators=None):
        data = {"media_type": "CAROUSEL", "children": ",".join(children), "caption": caption}
        if collaborators:
            data["collaborators"] = ",".join(collaborators)
        return self.post(f"{self.cfg.ig_user_id}/media", **data)["id"]

    def reel_container_resumable(self, caption, share_to_feed=True, thumb_offset_ms=None, collaborators=None):
        data = {"media_type": "REELS", "upload_type": "resumable", "caption": caption,
                "share_to_feed": "true" if share_to_feed else "false"}
        if thumb_offset_ms is not None:
            data["thumb_offset"] = str(int(thumb_offset_ms))
        if collaborators:
            data["collaborators"] = ",".join(collaborators)
        res = self.post(f"{self.cfg.ig_user_id}/media", **data)
        return res["id"], res["uri"]

    def story_container(self, image_url):
        """A photo story. Stories take no caption, and the API can't add stickers, links or mentions."""
        return self._url_container(media_type="STORIES", image_url=image_url)

    def story_container_resumable(self):
        """A video story, uploaded from the Mac like a Reel (no public link needed)."""
        res = self.post(f"{self.cfg.ig_user_id}/media", media_type="STORIES", upload_type="resumable")
        return res["id"], res["uri"]

    def upload_video(self, upload_uri, path):
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            body = f.read()
        headers = {"Authorization": f"OAuth {self.cfg.token}", "offset": "0", "file_size": str(size)}
        # No low-level retry: resending from offset 0 to a half-filled upload is refused. See upload_in_new_container.
        res = self.http.request("POST", upload_uri, raw_body=body, headers=headers, retries=0)
        if not res.get("success", True):
            raise ApiError(f"Video upload was not accepted: {res}", body=redact(json.dumps(res)[:1000], self.cfg.secrets()))
        return res

    def upload_in_new_container(self, make_container, path, on_container=None, on_failure=None):
        """Create a container and upload the video into it. If the upload reports an error, first check whether
        the video arrived anyway; only if it didn't, start over in a new container.

        This can't post twice: a container shows up on the account only after `publish_container`, which is
        never called here, and the abandoned ones expire unseen after 24 hours.
        """
        for wait in UPLOAD_RETRY_WAITS + (None,):
            container, uri = make_container()
            if on_container:
                on_container(container)
            try:
                self.upload_video(uri, path)
                return container
            except ApiError as e:
                arrived = self._arrived(container)
                if on_failure:
                    on_failure(container, e, arrived)
                if arrived:
                    return container
                if wait is None:
                    raise
                self.sleep(wait)

    def _arrived(self, container_id):
        """Did the video get there despite the upload error? Never raises: "can't tell" counts as no."""
        try:
            return self.wait_until_ready(container_id, timeout_s=UPLOAD_CHECK_S) == "FINISHED"
        except ApiError:
            return False

    def wait_until_ready(self, container_id, timeout_s=600, every_s=5):
        waited = 0
        while True:
            status = self.get(container_id, fields="status_code,status").get("status_code")
            if status in ("FINISHED", "PUBLISHED"):
                return status
            if status in ("ERROR", "EXPIRED"):
                detail = self.get(container_id, fields="status").get("status")
                raise ApiError(f"Container {container_id} is {status}: {detail}")
            if waited >= timeout_s:
                raise ApiError(f"Container {container_id} still {status} after {timeout_s}s")
            self.sleep(every_s)
            waited += every_s

    def publish_container(self, container_id):
        return self.post(f"{self.cfg.ig_user_id}/media_publish", creation_id=container_id)["id"]

    def permalink(self, media_id):
        return self.get(media_id, fields="permalink,timestamp")


def _breakdown(payload):
    """{metric: {dimension value: number}} from a total_value breakdown."""
    out = {}
    for row in payload.get("data", []):
        for bd in (row.get("total_value") or {}).get("breakdowns") or []:
            split = out.setdefault(row.get("name"), {})
            for r in bd.get("results") or []:
                key = " / ".join(str(v) for v in r.get("dimension_values") or []) or "?"
                split[key] = split.get(key, 0) + (r.get("value") or 0)
    return out


def _values(payload):
    out = {}
    for row in payload.get("data", []):
        name = row.get("name")
        if "total_value" in row:
            out[name] = row["total_value"].get("value")
        elif row.get("values"):
            vals = [v.get("value") for v in row["values"]]
            out[name] = vals[0] if len(vals) == 1 else vals
    return out
