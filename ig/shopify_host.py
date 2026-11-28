"""Host slide images in Shopify Files, because Instagram's API only takes photos by public URL.

Needs SHOPIFY_STORE (e.g. bad-without-reason.myshopify.com) and SHOPIFY_ADMIN_TOKEN from a custom app
with only the write_files scope. Files uploaded here aren't shown on the storefront.
"""
import json
import mimetypes
import os
import time

from .http import ApiError, Http, multipart

STAGE = """mutation($input:[StagedUploadInput!]!){stagedUploadsCreate(input:$input){
 stagedTargets{url resourceUrl parameters{name value}} userErrors{field message}}}"""
CREATE = """mutation($files:[FileCreateInput!]!){fileCreate(files:$files){
 files{id fileStatus ... on MediaImage{image{url}}} userErrors{field message}}}"""
DELETE = """mutation($ids:[ID!]!){fileDelete(fileIds:$ids){deletedFileIds userErrors{field message}}}"""
POLL = """query($id:ID!){node(id:$id){... on MediaImage{fileStatus image{url}}}}"""


class ShopifyHost:
    def __init__(self, config, http=None, sleep=time.sleep):
        store, token = config.shopify_store, config.shopify_token
        if not store or not token:
            raise SystemExit(
                "Photo posts need image hosting. Add SHOPIFY_STORE and SHOPIFY_ADMIN_TOKEN to .env "
                "(see README, 'Image hosting'), or put a public URL for each slide in the queue item."
            )
        self.endpoint = f"https://{store}/admin/api/{config.get('SHOPIFY_API_VERSION', '2025-10')}/graphql.json"
        self.token = token
        self.http = http or Http(secrets=config.secrets())
        self.sleep = sleep
        self.uploaded = []

    def _gql(self, query, variables):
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
