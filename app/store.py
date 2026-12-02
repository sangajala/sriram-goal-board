"""Read helpers that assemble goals with their milestones and steps.

Both entry points use a fixed number of queries regardless of how much data
they return, which matters against a remote database where every query is a
network round trip.
"""

from __future__ import annotations

from typing import Dict, List, Sequence

from .db import Connection, Row
from .schemas import GoalOut, MilestoneOut, StepOut


def _progress(step_rows: Sequence[Row]) -> int:
    if not step_rows:
        return 0
    done = sum(1 for s in step_rows if s["status"] == "done")
    return round(done * 100 / len(step_rows))


def _group_steps(step_rows: Sequence[Row]) -> Dict[int, List[Row]]:
    grouped: Dict[int, List[Row]] = {}
    for step in step_rows:
        grouped.setdefault(int(step["milestone_id"]), []).append(step)
    return grouped


def _build_goal(
    goal: Row,
    milestone_rows: Sequence[Row],
    steps_by_milestone: Dict[int, List[Row]],
) -> GoalOut:
    milestones: List[MilestoneOut] = []
    all_steps: List[Row] = []

    for m in milestone_rows:
        steps = steps_by_milestone.get(int(m["id"]), [])
        all_steps.extend(steps)
        milestones.append(
            MilestoneOut(
                id=int(m["id"]),
                goal_id=int(m["goal_id"]),
                title=m["title"],
                description=m["description"],
                status=m["status"],
                due_date=m["due_date"],
                position=int(m["position"]),
                steps=[
                    StepOut(
                        id=int(s["id"]),
                        milestone_id=int(s["milestone_id"]),
                        title=s["title"],
                        description=s["description"],
                        status=s["status"],
                        position=int(s["position"]),
                    )
                    for s in steps
                ],
            )
        )

    return GoalOut(
        id=int(goal["id"]),
        title=goal["title"],
        description=goal["description"],
        status=goal["status"],
        target_date=goal["target_date"],
        position=int(goal["position"]),
        milestone_count=len(milestones),
        step_count=len(all_steps),
        done_step_count=sum(1 for s in all_steps if s["status"] == "done"),
        progress=_progress(all_steps),
        milestones=milestones,
    )


def goal_tree(conn: Connection, goal_id: int) -> GoalOut:
    """One goal with every milestone and step nested under it. Three queries."""
    goal = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
    milestones = conn.execute(
        "SELECT * FROM milestones WHERE goal_id = ? ORDER BY position, id", (goal_id,)
    ).fetchall()
    steps = conn.execute(
        """
        SELECT s.* FROM steps s
        JOIN milestones m ON m.id = s.milestone_id
        WHERE m.goal_id = ?
        ORDER BY s.position, s.id
        """,
        (goal_id,),
    ).fetchall()
    return _build_goal(goal, milestones, _group_steps(steps))


def goal_list(conn: Connection, user_id: int) -> List[GoalOut]:
    """Every goal for a user, nested, ordered by board position.

    Three queries in total rather than three per goal.
    """
    goals = conn.execute(
        "SELECT * FROM goals WHERE user_id = ? ORDER BY position, id", (user_id,)
    ).fetchall()
    if not goals:
        return []

    milestones = conn.execute(
        """
        SELECT m.* FROM milestones m
        JOIN goals g ON g.id = m.goal_id
        WHERE g.user_id = ?
        ORDER BY m.position, m.id
        """,
        (user_id,),
    ).fetchall()
    steps = conn.execute(
        """
        SELECT s.* FROM steps s
        JOIN milestones m ON m.id = s.milestone_id
        JOIN goals g ON g.id = m.goal_id
        WHERE g.user_id = ?
        ORDER BY s.position, s.id
        """,
        (user_id,),
    ).fetchall()

    milestones_by_goal: Dict[int, List[Row]] = {}
    for milestone in milestones:
        milestones_by_goal.setdefault(int(milestone["goal_id"]), []).append(milestone)
    steps_by_milestone = _group_steps(steps)

    return [
        _build_goal(goal, milestones_by_goal.get(int(goal["id"]), []), steps_by_milestone)
        for goal in goals
    ]


def goal_as_text(goal: GoalOut) -> str:
    """Flatten a goal into the plain-text brief the agents read."""
    lines = [f"Goal: {goal.title}"]
    if goal.description:
        lines.append(f"Goal description: {goal.description}")
    lines.append(f"Goal status: {goal.status}")
    if goal.target_date:
        lines.append(f"Target date: {goal.target_date}")
    if not goal.milestones:
        lines.append("No milestones recorded yet.")
        return "\n".join(lines)

    lines.append(f"Progress: {goal.done_step_count}/{goal.step_count} steps done ({goal.progress}%)")
    lines.append("Milestones:")
    for index, milestone in enumerate(goal.milestones, start=1):
        due = f", due {milestone.due_date}" if milestone.due_date else ""
        lines.append(f"  {index}. [{milestone.status}{due}] {milestone.title}")
        if milestone.description:
            lines.append(f"     note: {milestone.description}")
        for step in milestone.steps:
            lines.append(f"     - [{step.status}] {step.title}")
            if step.description:
                lines.append(f"       note: {step.description}")
    return "\n".join(lines)
