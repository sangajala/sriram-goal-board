"""Shared FastAPI dependencies and ownership checks."""

from __future__ import annotations

from typing import Optional

from fastapi import Depends, Header, HTTPException, status

from .db import Connection, Row, connect
from .security import read_token


def current_user(authorization: Optional[str] = Header(default=None)) -> Row:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue")
    user_id = read_token(authorization.split(" ", 1)[1].strip())
    if user_id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired, sign in again")
    with connect() as conn:
        row = conn.execute(
            "SELECT id, email, name FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account no longer exists")
    return row


CurrentUser = Depends(current_user)


def owned_goal(conn: Connection, goal_id: int, user_id: int) -> Row:
    row = conn.execute(
        "SELECT * FROM goals WHERE id = ? AND user_id = ?", (goal_id, user_id)
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Goal not found")
    return row


def owned_milestone(conn: Connection, milestone_id: int, user_id: int) -> Row:
    row = conn.execute(
        """
        SELECT m.* FROM milestones m
        JOIN goals g ON g.id = m.goal_id
        WHERE m.id = ? AND g.user_id = ?
        """,
        (milestone_id, user_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Milestone not found")
    return row


def owned_step(conn: Connection, step_id: int, user_id: int) -> Row:
    row = conn.execute(
        """
        SELECT s.* FROM steps s
        JOIN milestones m ON m.id = s.milestone_id
        JOIN goals g ON g.id = m.goal_id
        WHERE s.id = ? AND g.user_id = ?
        """,
        (step_id, user_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Step not found")
    return row


def owned_entity(
    conn: Connection, entity_type: str, entity_id: int, user_id: int
) -> Row:
    """Resolve a goal, milestone, or step the user owns.

    Mind maps attach to any of the three, so they are looked up
    polymorphically; a type we do not recognise is a client error.
    """
    lookup = {
        "goal": owned_goal,
        "milestone": owned_milestone,
        "step": owned_step,
    }.get(entity_type)
    if lookup is None:
        # Literal 422 rather than the status constant, whose name differs
        # across Starlette versions.
        raise HTTPException(422, "entity_type must be one of: goal, milestone, step")
    return lookup(conn, entity_id, user_id)


def next_position(conn: Connection, table: str, column: str, parent_id: int) -> int:
    if table not in {"goals", "milestones", "steps"}:  # guard against injection
        raise ValueError(f"unexpected table {table!r}")
    if column not in {"user_id", "goal_id", "milestone_id"}:
        raise ValueError(f"unexpected column {column!r}")
    row = conn.execute(
        f"SELECT COALESCE(MAX(position), -1) + 1 AS pos FROM {table} WHERE {column} = ?",
        (parent_id,),
    ).fetchone()
    return int(row["pos"])
