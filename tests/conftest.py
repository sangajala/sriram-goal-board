"""Test setup.

The suite runs against either storage backend. By default it uses a local
SQLite file; set ``GOALBOARD_TEST_BACKEND=libsql`` to run the same tests
through the libSQL driver that Turso uses, which catches driver differences
(tuple rows, constraint-error types) without needing a hosted database.

    pytest tests -q                                   # sqlite3 driver
    GOALBOARD_TEST_BACKEND=libsql pytest tests -q      # libSQL driver
"""

import os
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="goalboard-tests-"))
BACKEND = os.environ.get("GOALBOARD_TEST_BACKEND", "sqlite").lower()

# These must be set before app.config is imported.
os.environ["GOALBOARD_DATA_DIR"] = str(_TMP)
os.environ["GOALBOARD_SECRET_KEY"] = "test-secret-key"
os.environ["ANTHROPIC_API_KEY"] = ""

if BACKEND == "libsql":
    # A local file through the libSQL client: same driver as Turso, no network.
    _DB_FILE = _TMP / "libsql-test.db"
    os.environ["TURSO_DATABASE_URL"] = str(_DB_FILE)
    os.environ.pop("TURSO_AUTH_TOKEN", None)
else:
    os.environ.pop("TURSO_DATABASE_URL", None)
    _DB_FILE = _TMP / "goalboard.db"

from fastapi.testclient import TestClient  # noqa: E402

from app.db import backend_name, init_db  # noqa: E402
from app.main import app  # noqa: E402


def pytest_report_header(config):
    return f"goal board storage backend: {backend_name()}"


@pytest.fixture()
def client():
    # Start every test from an empty database.
    for suffix in ("", "-wal", "-shm", "-journal"):
        candidate = Path(str(_DB_FILE) + suffix)
        if candidate.exists():
            candidate.unlink()
    init_db()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def auth(client):
    """A registered user's auth header."""
    response = client.post(
        "/api/auth/register",
        json={"email": "sam@example.com", "name": "Sam", "password": "goal-board-pw"},
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}
