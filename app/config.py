"""Runtime configuration, read once at import time.

Two deployment shapes are supported:

* **local** - a SQLite file under ``GOALBOARD_DATA_DIR``, the default.
* **remote** - a Turso (libSQL) database, used when ``TURSO_DATABASE_URL`` is
  set. This is what a serverless host such as Vercel needs, because its
  filesystem is read-only and per-instance.
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path


# A .env file is convenience only; the app runs fine on plain env vars.
def _load_dotenv() -> None:
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        # Real environment variables always win over the file.
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"

# --- storage ---------------------------------------------------------------

TURSO_DATABASE_URL = os.environ.get("TURSO_DATABASE_URL", "").strip()
TURSO_AUTH_TOKEN = os.environ.get("TURSO_AUTH_TOKEN", "").strip()
USE_REMOTE_DB = bool(TURSO_DATABASE_URL)

_DATA_DIR_SETTING = os.environ.get("GOALBOARD_DATA_DIR") or str(BASE_DIR / "data")
DATA_DIR = Path(_DATA_DIR_SETTING).expanduser()
DB_PATH = DATA_DIR / "goalboard.db"

# Only touch the filesystem when we are actually going to use it. On a
# read-only serverless filesystem this mkdir would otherwise fail at import.
if not USE_REMOTE_DB:
    DATA_DIR.mkdir(parents=True, exist_ok=True)

# --- agents ----------------------------------------------------------------

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "").strip()
MODEL = os.environ.get("GOALBOARD_MODEL", "claude-opus-5-5").strip() or "claude-opus-5-5"

# --- sessions --------------------------------------------------------------

TOKEN_TTL_SECONDS = int(float(os.environ.get("GOALBOARD_TOKEN_TTL_HOURS", "720")) * 3600)

# Creating the schema costs a round trip per statement, which is wasteful on
# every cold start against a remote database. Locally it is free and
# convenient, so default to on there and off for Turso, where
# `python -m scripts.init_db` is run once instead.
AUTO_INIT_DB = (
    os.environ.get("GOALBOARD_AUTO_INIT", "").strip().lower() in {"1", "true", "yes"}
    if os.environ.get("GOALBOARD_AUTO_INIT", "").strip()
    else not USE_REMOTE_DB
)

# Set by Vercel and most other serverless hosts.
IS_SERVERLESS = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))


def _secret_key() -> bytes:
    """The HMAC key used to sign session tokens.

    An explicit ``GOALBOARD_SECRET_KEY`` always wins. Running locally we
    generate one and keep it next to the database. On a serverless host we
    refuse to generate one: each instance would invent a different key, which
    logs people out at random. Better to fail at boot with a clear message.
    """
    from_env = os.environ.get("GOALBOARD_SECRET_KEY", "").strip()
    if from_env:
        return from_env.encode()

    if USE_REMOTE_DB or IS_SERVERLESS:
        raise RuntimeError(
            "GOALBOARD_SECRET_KEY must be set when running against a remote "
            "database or on a serverless host. Without a fixed key every "
            "instance signs sessions differently and users are logged out at "
            "random. Generate one with:\n"
            "    python3 -c 'import secrets; print(secrets.token_urlsafe(48))'"
        )

    key_path = DATA_DIR / "secret.key"
    if key_path.exists():
        return key_path.read_bytes()
    key = secrets.token_bytes(48)
    key_path.write_bytes(key)
    key_path.chmod(0o600)
    return key


SECRET_KEY = _secret_key()
