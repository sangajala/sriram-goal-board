"""Offline stand-ins for the agents.

These run whenever ANTHROPIC_API_KEY is missing or the API call fails, so the
app is never dead in the water. They are deliberately simple: a generic
plan-build-review arc rather than anything that pretends to be insight.
"""

from __future__ import annotations

from typing import Dict, List

_PHASES = [
    ("Clarify the outcome", "Write down what finished looks like and how you will measure it."),
    ("Gather what you need", "Collect the information, tools, people, and budget the work depends on."),
    ("Build the first version", "Produce the smallest useful version end to end, rough edges included."),
    ("Test it against reality", "Put it in front of real use and write down what broke or surprised you."),
    ("Refine and harden", "Fix what the test exposed and remove the weakest part of the plan."),
    ("Lock it in", "Make the result durable: document it, automate it, or hand it over."),
    ("Review and extend", "Measure the outcome against the target and decide the next move."),
    ("Share the result", "Tell the people who care what changed and what it means for them."),
]

_STEP_TEMPLATES = [
    ("Define done for “{title}”", "Write one sentence describing the finished state of this milestone."),
    ("Block time for “{title}”", "Put the work on the calendar so it competes with other commitments."),
    ("Do the core work", "Complete the main task this milestone exists for."),
    ("Check the result", "Verify the output against the definition of done you wrote."),
    ("Note what you learned", "Record anything that should change the rest of the plan."),
    ("Close it out", "Mark the milestone done and tidy any loose ends."),
    ("Identify the blocker", "Name the single thing most likely to stall this milestone."),
    ("Line up the next milestone", "Confirm the following milestone is still the right next move."),
    ("Ask for input", "Get a second opinion from someone who has done this before."),
    ("Write the handover", "Capture enough detail that someone else could pick this up."),
]


def plan_goal(title: str, description: str, count: int) -> Dict[str, object]:
    milestones: List[Dict[str, object]] = []
    for phase_title, phase_note in _PHASES[:count]:
        milestones.append(
            {
                "title": f"{phase_title}: {title}" if len(title) <= 40 else phase_title,
                "description": phase_note,
                "steps": [
                    {"title": name.format(title=phase_title), "description": note}
                    for name, note in _STEP_TEMPLATES[:3]
                ],
            }
        )
    return {
        "rationale": (
            "Built from the app's offline template: a clarify → build → test → "
            "lock-in arc. Set ANTHROPIC_API_KEY to get a plan written for this "
            "specific goal."
        ),
        "milestones": milestones,
    }


def breakdown_milestone(title: str, description: str, count: int) -> Dict[str, object]:
    steps = [
        {"title": name.format(title=title), "description": note}
        for name, note in _STEP_TEMPLATES[:count]
    ]
    return {
        "rationale": (
            "Built from the app's offline template. Set ANTHROPIC_API_KEY for "
            "steps written for this milestone."
        ),
        "steps": steps,
    }


def coach(goal_text: str, stats: Dict[str, int]) -> Dict[str, object]:
    total = stats.get("step_count", 0)
    done = stats.get("done_step_count", 0)
    blocked = stats.get("blocked_count", 0)
    in_progress = stats.get("in_progress_count", 0)
    not_started = max(total - done - blocked - in_progress, 0)

    if total == 0:
        summary = "This goal has no steps yet, so there is nothing to measure. Plan it out first."
    else:
        summary = (
            f"{done} of {total} steps are done ({round(done * 100 / total)}%). "
            f"{in_progress} in progress, {blocked} blocked, {not_started} not started."
        )

    risks: List[str] = []
    if blocked:
        risks.append(f"{blocked} step(s) are marked blocked and will not move on their own.")
    if in_progress > 3:
        risks.append(
            f"{in_progress} steps are in progress at once, which usually means none of them finish."
        )
    if total and done == 0:
        risks.append("Nothing is finished yet, so the plan is still untested.")
    if not risks:
        risks.append("No obvious risk from the counts alone.")

    actions: List[Dict[str, str]] = []
    if blocked:
        actions.append(
            {"title": "Unblock the blocked steps", "why": "Blocked work sets the pace for everything behind it."}
        )
    if in_progress > 3:
        actions.append(
            {"title": "Finish one in-progress step before starting another", "why": "Fewer open items means faster completion."}
        )
    if not_started and in_progress == 0:
        actions.append(
            {"title": "Start the first not-started step", "why": "Progress needs one step actually underway."}
        )
    if not actions:
        actions.append(
            {"title": "Pick the next step and set a date for it", "why": "An unscheduled step tends to stay unstarted."}
        )

    return {
        "summary": summary
        + " (Offline review based on step counts; set ANTHROPIC_API_KEY for a read of the actual content.)",
        "risks": risks,
        "next_actions": actions,
    }
