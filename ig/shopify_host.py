"""Host slide images in Shopify Files, because Instagram's API only takes photos by public URL.

Needs SHOPIFY_STORE (e.g. badwithoutreason.myshopify.com) and credentials for an app with the write_files
scope, either:
- SHOPIFY_CLIENT_ID and SHOPIFY_CLIENT_SECRET from a Dev Dashboard app installed on the store. A token is
  requested with the client credentials grant when the first upload starts (it lasts about 24 hours); or
- SHOPIFY_ADMIN_TOKEN from an older admin custom app (a fixed shpat_ token).
Files uploaded here aren't shown on the storefront.
"""
import json
import mimetypes
import os
import time
import urllib.parse

from .http import ApiError, Http, multipart, redact

STAGE = """mutation($input:[StagedUploadInput!]!){stagedUploadsCreate(input:$input){
 stagedTargets{url resourceUrl parameters{name value}} userErrors{field message}}}"""
CREATE = """mutation($files:[FileCreateInput!]!){fileCreate(files:$files){
 files{id fileStatus ... on MediaImage{image{url}}} userErrors{field message}}}"""
DELETE = """mutation($ids:[ID!]!){fileDelete(fileIds:$ids){deletedFileIds userErrors{field message}}}"""
POLL = """query($id:ID!){node(id:$id){... on MediaImage{fileStatus image{url}}}}"""


def normalize_store(value):
    """Accept 'badwithoutreason', 'badwithoutreason.myshopify.com' or a full https:// address."""
    store = value.strip().removeprefix("https://").removeprefix("http://").split("/")[0]
    return store if "." in store else f"{store}.myshopify.com"


class ShopifyHost:
    def __init__(self, config, http=None, sleep=time.sleep):
        store = config.shopify_store
        self.client_id, self.client_secret = config.get("SHOPIFY_CLIENT_ID"), config.get("SHOPIFY_CLIENT_SECRET")
        has_client = bool(self.client_id and self.client_secret)
        if not store or not (config.shopify_token or has_client):
            raise SystemExit(
                "Photo posts need image hosting. Add SHOPIFY_STORE plus SHOPIFY_CLIENT_ID and "
                "SHOPIFY_CLIENT_SECRET (or SHOPIFY_ADMIN_TOKEN) to .env (see README, 'Image hosting'), "
                "or put a public URL for each slide in the queue item."
            )
        self.store = normalize_store(store)
        self.endpoint = f"https://{self.store}/admin/api/{config.get('SHOPIFY_API_VERSION', '2025-10')}/graphql.json"
        # A fixed admin token wins if both are set; otherwise one is fetched on first use.
        self.token = config.shopify_token
        self.http = http or Http(secrets=config.secrets())
        self.sleep = sleep
        self.uploaded = []

    def _fetch_token(self):
        """Client credentials grant: trade the app's ID and secret for a short-lived admin token."""
        body = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": self.client_id,
                                       "client_secret": self.client_secret}).encode()
        status, payload = self.http.send(
            "POST", f"https://{self.store}/admin/oauth/access_token", body,
            {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        )
        try:
            parsed = json.loads(payload or b"{}")
        except ValueError:
            parsed = {}
        token = parsed.get("access_token") if isinstance(parsed, dict) else None
        if status >= 300 or not token:
            detail = ""
            if isinstance(parsed, dict):
                detail = parsed.get("error_description") or parsed.get("error") or parsed.get("errors") or ""
            raise ApiError(redact(
                f"Shopify refused the app's client ID and secret (HTTP {status}{', ' + str(detail) if detail else ''}). "
                "Check SHOPIFY_CLIENT_ID, SHOPIFY_CLIENT_SECRET and SHOPIFY_STORE, and that the app is installed "
                "on the store with the write_files scope.", self.http.secrets), status=status)
        self.http.secrets.append(token)
        return token

    def _gql(self, query, variables):
        if not self.token:
            self.token = self._fetch_token()
        res = self.http.request(
            "POST", self.endpoint,
            raw_body=json.dumps({"query": query, "variables": variables}).encode(),
            headers={"X-Shopify-Access-Token": self.token, "Content-Type": "application/json"},
        )
        if res.get("errors"):
            raise ApiError(f"Shopify: {res['errors']}")
        return res["data"]

    def upload(self, path, alt=""):
        name = os.path.basename(path)
        mime = mimetypes.guess_type(name)[0] or "image/jpeg"
        size = os.path.getsize(path)
        staged = self._gql(STAGE, {"input": [{"resource": "IMAGE", "filename": name, "mimeType": mime,
                                               "httpMethod": "POST", "fileSize": str(size)}]})
        block = staged["stagedUploadsCreate"]
        if block["userErrors"]:
            raise ApiError(f"Shopify staged upload: {block['userErrors']}")
        target = block["stagedTargets"][0]
        with open(path, "rb") as f:
            body, ctype = multipart([(p["name"], p["value"]) for p in target["parameters"]], "file", name, f.read(), mime)
        status, payload = self.http.send("POST", target["url"], body, {"Content-Type": ctype})
        if status >= 300:
            raise ApiError(f"Upload of {name} to Shopify storage failed: HTTP {status}")
        created = self._gql(CREATE, {"files": [{"originalSource": target["resourceUrl"], "contentType": "IMAGE",
                                                "alt": alt, "filename": name}]})["fileCreate"]
        if created["userErrors"]:
            raise ApiError(f"Shopify fileCreate: {created['userErrors']}")
        file_id = created["files"][0]["id"]
        for _ in range(60):
            node = self._gql(POLL, {"id": file_id})["node"] or {}
            if node.get("fileStatus") == "READY" and (node.get("image") or {}).get("url"):
                self.uploaded.append(file_id)
                return node["image"]["url"]
            if node.get("fileStatus") == "FAILED":
                raise ApiError(f"Shopify could not process {name}")
            self.sleep(2)
        raise ApiError(f"Shopify still processing {name} after 2 minutes")

    def cleanup(self):
        """Delete this run's uploads. Instagram keeps its own copy once a post is published."""
        if not self.uploaded:
            return []
        res = self._gql(DELETE, {"ids": self.uploaded})["fileDelete"]
        if res["userErrors"]:
            raise ApiError(f"Shopify fileDelete: {res['userErrors']}")
        self.uploaded = []
        return res["deletedFileIds"]
