"""Storage layer.

Talks to either a local SQLite file or a remote Turso (libSQL) database. The
two drivers differ in ways that matter, so both are wrapped in one small
adapter and the rest of the app sees a single interface:

* libSQL returns plain tuples and has no ``row_factory``; the app indexes rows
  by column name, so rows are wrapped in :class:`Row` for both backends.
* libSQL reports a constraint violation as a bare ``ValueError``, while
  sqlite3 raises ``sqlite3.IntegrityError``; both are re-raised as
  :class:`IntegrityError`.

Wrapping both backends identically means the test suite exercises the same row
type and error type that production uses.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator, Sequence

from .config import DB_PATH, TURSO_AUTH_TOKEN, TURSO_DATABASE_URL, USE_REMOTE_DB

SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS users (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        email         TEXT NOT NULL UNIQUE,
        name          TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        created_at    TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS goals (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title       TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        status      TEXT NOT NULL DEFAULT 'not_started',
        target_date TEXT,
        position    INTEGER NOT NULL DEFAULT 0,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS milestones (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        goal_id     INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
        title       TEXT NOT NULL,
        description TEXT NOT NULL DEFAULT '',
        status      TEXT NOT NULL DEFAULT 'not_started',
        due_date    TEXT,
        position    INTEGER NOT NULL DEFAULT 0,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS steps (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        milestone_id INTEGER NOT NULL REFERENCES milestones(id) ON DELETE CASCADE,
        title        TEXT NOT NULL,
        description  TEXT NOT NULL DEFAULT '',
        status       TEXT NOT NULL DEFAULT 'not_started',
        position     INTEGER NOT NULL DEFAULT 0,
        created_at   TEXT NOT NULL,
        updated_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_runs (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        agent      TEXT NOT NULL,
        goal_id    INTEGER,
        source     TEXT NOT NULL,
        summary    TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS mind_maps (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        entity_type TEXT NOT NULL,
        entity_id   INTEGER NOT NULL,
        title       TEXT NOT NULL DEFAULT '',
        data        TEXT NOT NULL,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL,
        UNIQUE (entity_type, entity_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_goals_user ON goals(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_milestones_goal ON milestones(goal_id)",
    "CREATE INDEX IF NOT EXISTS idx_steps_milestone ON steps(milestone_id)",
    "CREATE INDEX IF NOT EXISTS idx_agent_runs_user ON agent_runs(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_mind_maps_user ON mind_maps(user_id)",
    "CREATE INDEX IF NOT EXISTS idx_mind_maps_entity ON mind_maps(entity_type, entity_id)",
]


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class IntegrityError(Exception):
    """A constraint violation, raised the same way by either backend."""


class Row(Mapping):
    """A result row addressable by column name or position."""

    __slots__ = ("_columns", "_values")

    def __init__(self, columns: Sequence[str], values: Sequence[Any]) -> None:
        self._columns = columns
        self._values = tuple(values)

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, str):
            try:
                return self._values[self._columns.index(key)]
            except ValueError:
                raise KeyError(key) from None
        return self._values[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._columns)

    def __len__(self) -> int:
        return len(self._columns)

    def keys(self) -> Sequence[str]:  # type: ignore[override]
        return self._columns

    def __repr__(self) -> str:
        return f"Row({dict(zip(self._columns, self._values))!r})"


def _is_integrity_error(exc: BaseException) -> bool:
    if isinstance(exc, sqlite3.IntegrityError):
        return True
    # libSQL surfaces constraint failures as plain ValueError.
    return isinstance(exc, ValueError) and "constraint failed" in str(exc).lower()


class Cursor:
    """Wraps a driver cursor so every row comes back as a :class:`Row`."""

    __slots__ = ("_raw", "_columns")

    def __init__(self, raw: Any) -> None:
        self._raw = raw
        description = getattr(raw, "description", None)
        self._columns = tuple(d[0] for d in description) if description else ()

    def fetchone(self) -> Row | None:
        values = self._raw.fetchone()
        return None if values is None else Row(self._columns, values)

    def fetchall(self) -> list[Row]:
        return [Row(self._columns, values) for values in self._raw.fetchall()]

    @property
    def lastrowid(self) -> int | None:
        return self._raw.lastrowid

    @property
    def rowcount(self) -> int:
        return self._raw.rowcount


class Connection:
    """The only database interface the rest of the app uses."""

    __slots__ = ("_raw",)

    def __init__(self, raw: Any) -> None:
        self._raw = raw

    def execute(self, sql: str, params: Sequence[Any] = ()) -> Cursor:
        try:
            return Cursor(self._raw.execute(sql, tuple(params)))
        except Exception as exc:
            if _is_integrity_error(exc):
                raise IntegrityError(str(exc)) from exc
            raise

    def close(self) -> None:
        try:
            self._raw.close()
        except Exception:  # pragma: no cover - closing must never mask errors
            pass


def _open() -> Any:
    """Open a raw driver connection in autocommit mode."""
    if USE_REMOTE_DB:
        import libsql

        return libsql.connect(
            TURSO_DATABASE_URL,
            auth_token=TURSO_AUTH_TOKEN,
            isolation_level=None,
        )
    return sqlite3.connect(DB_PATH, timeout=30.0, isolation_level=None)


@contextmanager
def connect() -> Iterator[Connection]:
    raw = _open()
    connection = Connection(raw)
    try:
        if not USE_REMOTE_DB:
            # Meaningless against a remote server, which manages its own
            # journal; foreign keys are enforced explicitly in the queries.
            connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA foreign_keys = ON")
        yield connection
    finally:
        connection.close()


@contextmanager
def transaction() -> Iterator[Connection]:
    """Connection wrapped in an explicit transaction."""
    with connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
        except Exception:
            connection.execute("ROLLBACK")
            raise
        else:
            connection.execute("COMMIT")


def init_db() -> None:
    """Create the schema. Safe to run repeatedly."""
    with connect() as connection:
        for statement in SCHEMA_STATEMENTS:
            connection.execute(statement)


def backend_name() -> str:
    return "turso" if USE_REMOTE_DB else "sqlite"
