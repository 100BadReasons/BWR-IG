"""Small HTTP layer on the standard library, so the tools need no installs.

Every error message passes through `redact` so a token in a URL or header never reaches the screen.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid


class ApiError(Exception):
    def __init__(self, message, status=None, code=None, subcode=None, body=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.subcode = subcode
        self.body = body


def redact(text, secrets):
    text = str(text)
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text


class Http:
    """Thin wrapper; tests replace `send` with a fake."""

    def __init__(self, secrets=(), timeout=60, retries=2, sleep=time.sleep):
        self.secrets = list(secrets)
        self.timeout = timeout
        self.retries = retries
        self.sleep = sleep

    def send(self, method, url, data=None, headers=None):
        req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def request(self, method, url, params=None, data=None, headers=None, raw_body=None, retries=None):
        retries = self.retries if retries is None else retries
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        body = raw_body
        if data is not None:
            body = urllib.parse.urlencode(data).encode()
            headers = dict(headers or {}, **{"Content-Type": "application/x-www-form-urlencoded"})
        attempt = 0
        while True:
            try:
                status, payload = self.send(method, url, body, headers)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt < retries:
                    attempt += 1
                    self.sleep(2 * attempt)
                    continue
                raise ApiError(redact(f"Network error calling {url.split('?')[0]}: {e}", self.secrets))
            if status >= 500 and attempt < retries:
                attempt += 1
                self.sleep(2 * attempt)
                continue
            try:
                parsed = json.loads(payload or b"{}")
            except ValueError:
                parsed = {"raw": payload.decode(errors="replace")[:500]}
            if status >= 400 or (isinstance(parsed, dict) and "error" in parsed):
                err = parsed.get("error", {}) if isinstance(parsed, dict) else {}
                debug = parsed.get("debug_info") if isinstance(parsed, dict) else None  # the video upload host's shape
                debug = debug if isinstance(debug, dict) else {}
                msg = err.get("error_user_msg") or err.get("message") or debug.get("message") or f"HTTP {status}"
                raise ApiError(
                    redact(f"{msg} (HTTP {status}, code {err.get('code')}, subcode {err.get('error_subcode')})", self.secrets),
                    status=status, code=err.get("code"), subcode=err.get("error_subcode"),
                    body=redact(json.dumps(parsed)[:1000], self.secrets),
                )
            return parsed


def multipart(fields, file_field, filename, content, content_type):
    """Encode a multipart/form-data body. Returns (body, content-type header)."""
    boundary = uuid.uuid4().hex
    parts = []
    for name, value in fields:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    parts.append(
        (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{filename}\"\r\n"
         f"Content-Type: {content_type}\r\n\r\n").encode()
    )
    parts.append(content)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"
