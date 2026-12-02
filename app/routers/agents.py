"""HTTP surface for the AI agents.

Every agent returns a *preview*. Nothing is written to the database until the
user posts it back to the matching /apply endpoint, so a suggestion can be
edited or discarded.
"""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, status

from ..agents import registry
from ..agents.client import ai_enabled
from ..config import MODEL
from ..db import Row, connect, transaction, utcnow
from ..deps import CurrentUser, next_position, owned_goal, owned_milestone
from ..schemas import (
    AgentStatus,
    BreakdownApplyRequest,
    BreakdownRequest,
    BreakdownResponse,
    CoachRequest,
    CoachResponse,
    GoalOut,
    NextAction,
    PlanApplyRequest,
    PlannedMilestone,
    PlannedStep,
    PlanRequest,
    PlanResponse,
)
from ..store import goal_as_text, goal_tree

router = APIRouter(prefix="/api/agents", tags=["agents"])


def _log_run(user_id: int, agent: str, goal_id: int | None, source: str, summary: str) -> None:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO agent_runs (user_id, agent, goal_id, source, summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, agent, goal_id, source, summary[:500], utcnow()),
        )


@router.get("/status", response_model=AgentStatus)
def agent_status(user: Row = CurrentUser) -> AgentStatus:
    return AgentStatus(ai_enabled=ai_enabled(), model=MODEL, agents=registry.AGENTS)


# --- Planner ----------------------------------------------------------------


@router.post("/plan", response_model=PlanResponse)
def plan(body: PlanRequest, user: Row = CurrentUser) -> PlanResponse:
    with connect() as conn:
        owned_goal(conn, body.goal_id, int(user["id"]))
        goal = goal_tree(conn, body.goal_id)

    existing = goal_as_text(goal) if goal.milestones else ""
    payload, source = registry.plan_goal(
        title=goal.title,
        description=goal.description,
        notes=body.notes,
        milestone_count=body.milestone_count,
        existing=existing,
    )
    milestones = [
        PlannedMilestone(
            title=str(m.get("title", "")).strip() or "Untitled milestone",
            description=str(m.get("description", "")),
            steps=[
                PlannedStep(
                    title=str(s.get("title", "")).strip() or "Untitled step",
                    description=str(s.get("description", "")),
                )
                for s in (m.get("steps") or [])
                if isinstance(s, dict)
            ],
        )
        for m in (payload.get("milestones") or [])
        if isinstance(m, dict)
    ]
    _log_run(int(user["id"]), "planner", goal.id, source, f"{len(milestones)} milestones proposed")
    return PlanResponse(source=source, rationale=str(payload.get("rationale", "")), milestones=milestones)


@router.post("/plan/apply", response_model=GoalOut, status_code=status.HTTP_201_CREATED)
def apply_plan(body: PlanApplyRequest, user: Row = CurrentUser) -> GoalOut:
    now = utcnow()
    with transaction() as conn:
        owned_goal(conn, body.goal_id, int(user["id"]))
        position = next_position(conn, "milestones", "goal_id", body.goal_id)
        for milestone in body.milestones:
            cursor = conn.execute(
                """
                INSERT INTO milestones
                    (goal_id, title, description, status, position, created_at, updated_at)
                VALUES (?, ?, ?, 'not_started', ?, ?, ?)
                """,
                (body.goal_id, milestone.title, milestone.description, position, now, now),
            )
            milestone_id = int(cursor.lastrowid)
            position += 1
            for step_index, step in enumerate(milestone.steps):
                conn.execute(
                    """
                    INSERT INTO steps
                        (milestone_id, title, description, status, position, created_at, updated_at)
                    VALUES (?, ?, ?, 'not_started', ?, ?, ?)
                    """,
                    (milestone_id, step.title, step.description, step_index, now, now),
                )
        return goal_tree(conn, body.goal_id)


# --- Breakdown --------------------------------------------------------------


@router.post("/breakdown", response_model=BreakdownResponse)
def breakdown(body: BreakdownRequest, user: Row = CurrentUser) -> BreakdownResponse:
    with connect() as conn:
        milestone = owned_milestone(conn, body.milestone_id, int(user["id"]))
        goal = goal_tree(conn, int(milestone["goal_id"]))

    current = next((m for m in goal.milestones if m.id == body.milestone_id), None)
    existing = (
        "\n".join(f"- [{s.status}] {s.title}" for s in current.steps)
        if current and current.steps
        else ""
    )
    payload, source = registry.breakdown_milestone(
        goal_title=goal.title,
        title=milestone["title"],
        description=milestone["description"],
        notes=body.notes,
        step_count=body.step_count,
        existing=existing,
    )
    steps = [
        PlannedStep(
            title=str(s.get("title", "")).strip() or "Untitled step",
            description=str(s.get("description", "")),
        )
        for s in (payload.get("steps") or [])
        if isinstance(s, dict)
    ]
    _log_run(int(user["id"]), "breakdown", goal.id, source, f"{len(steps)} steps proposed")
    return BreakdownResponse(source=source, rationale=str(payload.get("rationale", "")), steps=steps)


@router.post("/breakdown/apply", response_model=GoalOut, status_code=status.HTTP_201_CREATED)
def apply_breakdown(body: BreakdownApplyRequest, user: Row = CurrentUser) -> GoalOut:
    now = utcnow()
    with transaction() as conn:
        milestone = owned_milestone(conn, body.milestone_id, int(user["id"]))
        position = next_position(conn, "steps", "milestone_id", body.milestone_id)
        for step in body.steps:
            conn.execute(
                """
                INSERT INTO steps
                    (milestone_id, title, description, status, position, created_at, updated_at)
                VALUES (?, ?, ?, 'not_started', ?, ?, ?)
                """,
                (body.milestone_id, step.title, step.description, position, now, now),
            )
            position += 1
        return goal_tree(conn, int(milestone["goal_id"]))


# --- Coach ------------------------------------------------------------------


@router.post("/coach", response_model=CoachResponse)
def coach(body: CoachRequest, user: Row = CurrentUser) -> CoachResponse:
    with connect() as conn:
        owned_goal(conn, body.goal_id, int(user["id"]))
        goal = goal_tree(conn, body.goal_id)

    all_steps = [s for m in goal.milestones for s in m.steps]
    stats = {
        "step_count": goal.step_count,
        "done_step_count": goal.done_step_count,
        "blocked_count": sum(1 for s in all_steps if s.status == "blocked"),
        "in_progress_count": sum(1 for s in all_steps if s.status == "in_progress"),
    }
    payload, source = registry.coach(
        goal_text=goal_as_text(goal), question=body.question, stats=stats
    )
    risks: List[str] = [str(r) for r in (payload.get("risks") or []) if str(r).strip()]
    actions = [
        NextAction(title=str(a.get("title", "")).strip(), why=str(a.get("why", "")))
        for a in (payload.get("next_actions") or [])
        if isinstance(a, dict) and str(a.get("title", "")).strip()
    ]
    _log_run(int(user["id"]), "coach", goal.id, source, str(payload.get("summary", "")))
    return CoachResponse(
        source=source,
        summary=str(payload.get("summary", "")),
        risks=risks,
        next_actions=actions,
    )
