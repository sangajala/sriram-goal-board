"""CRUD for goals, milestones, and steps."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Response, status

from ..db import Connection, Row, connect, transaction, utcnow
from ..deps import CurrentUser, next_position, owned_goal, owned_milestone, owned_step
from ..schemas import (
    GoalCreate,
    GoalOut,
    GoalUpdate,
    MilestoneCreate,
    MilestoneOut,
    MilestoneUpdate,
    StepCreate,
    StepOut,
    StepUpdate,
)
from ..store import goal_list, goal_tree

router = APIRouter(prefix="/api", tags=["board"])


def _apply_updates(
    conn: Connection, table: str, row_id: int, fields: dict
) -> None:
    """Write only the fields the client actually sent."""
    if table not in {"goals", "milestones", "steps"}:
        raise ValueError(f"unexpected table {table!r}")
    allowed = {
        "goals": {"title", "description", "status", "target_date", "position"},
        "milestones": {"title", "description", "status", "due_date", "position"},
        "steps": {"title", "description", "status", "position"},
    }[table]
    changes = {k: v for k, v in fields.items() if k in allowed}
    if not changes:
        return
    assignments = ", ".join(f"{key} = ?" for key in changes)
    conn.execute(
        f"UPDATE {table} SET {assignments}, updated_at = ? WHERE id = ?",
        (*changes.values(), utcnow(), row_id),
    )


# --- Goals ------------------------------------------------------------------


@router.get("/goals", response_model=List[GoalOut])
def list_goals(user: Row = CurrentUser) -> List[GoalOut]:
    with connect() as conn:
        return goal_list(conn, int(user["id"]))


@router.post("/goals", response_model=GoalOut, status_code=status.HTTP_201_CREATED)
def create_goal(body: GoalCreate, user: Row = CurrentUser) -> GoalOut:
    now = utcnow()
    with transaction() as conn:
        position = next_position(conn, "goals", "user_id", int(user["id"]))
        cursor = conn.execute(
            """
            INSERT INTO goals
                (user_id, title, description, status, target_date, position, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(user["id"]),
                body.title,
                body.description,
                body.status,
                body.target_date or None,
                position,
                now,
                now,
            ),
        )
        return goal_tree(conn, int(cursor.lastrowid))


@router.get("/goals/{goal_id}", response_model=GoalOut)
def read_goal(goal_id: int, user: Row = CurrentUser) -> GoalOut:
    with connect() as conn:
        owned_goal(conn, goal_id, int(user["id"]))
        return goal_tree(conn, goal_id)


@router.patch("/goals/{goal_id}", response_model=GoalOut)
def update_goal(goal_id: int, body: GoalUpdate, user: Row = CurrentUser) -> GoalOut:
    with transaction() as conn:
        owned_goal(conn, goal_id, int(user["id"]))
        _apply_updates(conn, "goals", goal_id, body.model_dump(exclude_unset=True))
        return goal_tree(conn, goal_id)


@router.delete("/goals/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_goal(goal_id: int, user: Row = CurrentUser) -> Response:
    with transaction() as conn:
        owned_goal(conn, goal_id, int(user["id"]))
        # Mind maps attach polymorphically, so no foreign key covers them.
        # They must go before the rows their subqueries read.
        conn.execute(
            "DELETE FROM mind_maps WHERE entity_type = 'step' AND entity_id IN "
            "(SELECT s.id FROM steps s JOIN milestones m ON m.id = s.milestone_id "
            " WHERE m.goal_id = ?)",
            (goal_id,),
        )
        conn.execute(
            "DELETE FROM mind_maps WHERE entity_type = 'milestone' AND entity_id IN "
            "(SELECT id FROM milestones WHERE goal_id = ?)",
            (goal_id,),
        )
        conn.execute(
            "DELETE FROM mind_maps WHERE entity_type = 'goal' AND entity_id = ?",
            (goal_id,),
        )
        # Deleted explicitly rather than relying on ON DELETE CASCADE: a
        # remote libSQL server will not honour this connection's
        # PRAGMA foreign_keys setting.
        conn.execute(
            "DELETE FROM steps WHERE milestone_id IN "
            "(SELECT id FROM milestones WHERE goal_id = ?)",
            (goal_id,),
        )
        conn.execute("DELETE FROM milestones WHERE goal_id = ?", (goal_id,))
        conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Milestones -------------------------------------------------------------


@router.post(
    "/goals/{goal_id}/milestones",
    response_model=MilestoneOut,
    status_code=status.HTTP_201_CREATED,
)
def create_milestone(
    goal_id: int, body: MilestoneCreate, user: Row = CurrentUser
) -> MilestoneOut:
    now = utcnow()
    with transaction() as conn:
        owned_goal(conn, goal_id, int(user["id"]))
        position = next_position(conn, "milestones", "goal_id", goal_id)
        cursor = conn.execute(
            """
            INSERT INTO milestones
                (goal_id, title, description, status, due_date, position, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                goal_id,
                body.title,
                body.description,
                body.status,
                body.due_date or None,
                position,
                now,
                now,
            ),
        )
        milestone_id = int(cursor.lastrowid)
    return MilestoneOut(
        id=milestone_id,
        goal_id=goal_id,
        title=body.title,
        description=body.description,
        status=body.status,
        due_date=body.due_date or None,
        position=position,
        steps=[],
    )


@router.patch("/milestones/{milestone_id}", response_model=GoalOut)
def update_milestone(
    milestone_id: int, body: MilestoneUpdate, user: Row = CurrentUser
) -> GoalOut:
    with transaction() as conn:
        milestone = owned_milestone(conn, milestone_id, int(user["id"]))
        _apply_updates(conn, "milestones", milestone_id, body.model_dump(exclude_unset=True))
        return goal_tree(conn, int(milestone["goal_id"]))


@router.delete("/milestones/{milestone_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_milestone(milestone_id: int, user: Row = CurrentUser) -> Response:
    with transaction() as conn:
        owned_milestone(conn, milestone_id, int(user["id"]))
        conn.execute(
            "DELETE FROM mind_maps WHERE entity_type = 'step' AND entity_id IN "
            "(SELECT id FROM steps WHERE milestone_id = ?)",
            (milestone_id,),
        )
        conn.execute(
            "DELETE FROM mind_maps WHERE entity_type = 'milestone' AND entity_id = ?",
            (milestone_id,),
        )
        conn.execute("DELETE FROM steps WHERE milestone_id = ?", (milestone_id,))
        conn.execute("DELETE FROM milestones WHERE id = ?", (milestone_id,))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Steps ------------------------------------------------------------------


@router.post(
    "/milestones/{milestone_id}/steps",
    response_model=StepOut,
    status_code=status.HTTP_201_CREATED,
)
def create_step(
    milestone_id: int, body: StepCreate, user: Row = CurrentUser
) -> StepOut:
    now = utcnow()
    with transaction() as conn:
        owned_milestone(conn, milestone_id, int(user["id"]))
        position = next_position(conn, "steps", "milestone_id", milestone_id)
        cursor = conn.execute(
            """
            INSERT INTO steps
                (milestone_id, title, description, status, position, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (milestone_id, body.title, body.description, body.status, position, now, now),
        )
        step_id = int(cursor.lastrowid)
    return StepOut(
        id=step_id,
        milestone_id=milestone_id,
        title=body.title,
        description=body.description,
        status=body.status,
        position=position,
    )


@router.patch("/steps/{step_id}", response_model=GoalOut)
def update_step(step_id: int, body: StepUpdate, user: Row = CurrentUser) -> GoalOut:
    with transaction() as conn:
        step = owned_step(conn, step_id, int(user["id"]))
        _apply_updates(conn, "steps", step_id, body.model_dump(exclude_unset=True))
        milestone = conn.execute(
            "SELECT goal_id FROM milestones WHERE id = ?", (int(step["milestone_id"]),)
        ).fetchone()
        return goal_tree(conn, int(milestone["goal_id"]))


@router.delete("/steps/{step_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_step(step_id: int, user: Row = CurrentUser) -> Response:
    with transaction() as conn:
        owned_step(conn, step_id, int(user["id"]))
        conn.execute(
            "DELETE FROM mind_maps WHERE entity_type = 'step' AND entity_id = ?",
            (step_id,),
        )
        conn.execute("DELETE FROM steps WHERE id = ?", (step_id,))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
