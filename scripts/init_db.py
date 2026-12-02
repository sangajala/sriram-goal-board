"""Create the database schema. Run once per database.

    # local SQLite file (run.sh does this for you)
    python -m scripts.init_db

    # remote Turso database
    TURSO_DATABASE_URL=libsql://your-db.turso.io \
    TURSO_AUTH_TOKEN=... \
    GOALBOARD_SECRET_KEY=any-value-for-this-command \
    python -m scripts.init_db

Every statement is CREATE TABLE/INDEX IF NOT EXISTS, so running it again on an
existing database changes nothing and destroys nothing.
"""

from __future__ import annotations

import sys

from app.config import TURSO_DATABASE_URL, USE_REMOTE_DB
from app.db import SCHEMA_STATEMENTS, backend_name, connect, init_db


def main() -> int:
    target = TURSO_DATABASE_URL if USE_REMOTE_DB else "local SQLite file"
    print(f"Backend : {backend_name()}")
    print(f"Target  : {target}")

    try:
        init_db()
    except Exception as exc:
        print(f"\nFailed to create the schema: {type(exc).__name__}: {exc}", file=sys.stderr)
        if USE_REMOTE_DB:
            print(
                "\nCheck that TURSO_DATABASE_URL and TURSO_AUTH_TOKEN are correct. "
                "The URL looks like libsql://<name>-<org>.turso.io",
                file=sys.stderr,
            )
        return 1

    with connect() as conn:
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "ORDER BY name"
        ).fetchall()

    print(f"\nApplied {len(SCHEMA_STATEMENTS)} statements.")
    print("Tables  : " + ", ".join(row["name"] for row in tables))
    print("\nDone.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
