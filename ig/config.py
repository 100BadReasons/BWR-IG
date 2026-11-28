"""Settings for the BWR Instagram tools.

Values come from the environment, then from the repo's .env file (never committed).
The access token is never printed or written anywhere by these tools.
"""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_MANAGER = (
    Path.home()
    / "Library/Mobile Documents/com~apple~CloudDocs/Desktop/Bad Without Reason/IG/Manager"
)


def _read_env_file(path):
    values = {}
    if not path.exists():
        return values
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


class Config:
    def __init__(self, env=None, env_file=None):
        file_values = _read_env_file(Path(env_file) if env_file else REPO / ".env")
        source = dict(file_values)
        source.update(env if env is not None else os.environ)
        self._source = source

    def get(self, key, default=None):
        value = self._source.get(key)
        return value if value not in (None, "") else default

    def require(self, key):
        value = self.get(key)
        if not value:
            raise SystemExit(f"{key} is not set. Add it to {REPO / '.env'}.")
        return value

    @property
    def token(self):
        return self.require("IG_ACCESS_TOKEN")

    @property
    def ig_user_id(self):
        return self.require("IG_BUSINESS_ACCOUNT_ID")

    @property
    def graph_version(self):
        return self.get("IG_GRAPH_VERSION", "v23.0")

    @property
    def manager_dir(self):
        return Path(self.get("IG_MANAGER_DIR", str(DEFAULT_MANAGER))).expanduser()

    @property
    def queue_dir(self):
        return self.manager_dir / "Queue"

    @property
    def posts_dir(self):
        default = self.manager_dir.parent.parent / "Brand DNA" / "Instagram" / "Posts"
        return Path(self.get("IG_POSTS_DIR", str(default))).expanduser()

    @property
    def shopify_store(self):
        return self.get("SHOPIFY_STORE")

    @property
    def shopify_token(self):
        return self.get("SHOPIFY_ADMIN_TOKEN")

    def secrets(self):
        """Values that must never appear in output."""
        return [v for k, v in self._source.items() if v and ("TOKEN" in k or "SECRET" in k)]
