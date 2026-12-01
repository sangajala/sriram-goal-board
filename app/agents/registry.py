"""The agent roster: prompts, schemas, and the call each one makes.

Three agents, each a single structured request to Claude:

  planner    a goal  ->  milestones, each with its first steps
  breakdown  a milestone  ->  concrete steps
  coach      the whole goal tree  ->  progress read, risks, next actions

Each returns ``(payload, source)`` where source is "claude" or "offline", so
the UI can be honest about where the suggestion came from.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Tuple

from . import fallback
from .client import AgentUnavailable, ai_enabled, ask_json

logger = logging.getLogger(__name__)

AGENTS = [
    {
        "key": "planner",
        "name": "Planner",
        "blurb": "Turns a goal into milestones, each with its opening steps.",
    },
    {
        "key": "breakdown",
        "name": "Breakdown",
        "blurb": "Splits one milestone into concrete, finishable steps.",
    },
    {
        "key": "coach",
        "name": "Coach",
        "blurb": "Reads the whole goal and names the risks and next actions.",
    },
]

_STEP_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string", "description": "An action, 3-12 words, starting with a verb."},
        "description": {"type": "string", "description": "One or two sentences on how to do it."},
    },
    "required": ["title", "description"],
    "additionalProperties": False,
}

_PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "rationale": {
            "type": "string",
            "description": "One or two sentences on how this plan is sequenced.",
        },
        "milestones": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "A checkable outcome, not a task."},
                    "description": {"type": "string", "description": "What finished looks like."},
                    "steps": {"type": "array", "items": _STEP_SCHEMA},
                },
                "required": ["title", "description", "steps"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["rationale", "milestones"],
    "additionalProperties": False,
}

_BREAKDOWN_SCHEMA = {
    "type": "object",
    "properties": {
        "rationale": {"type": "string"},
        "steps": {"type": "array", "items": _STEP_SCHEMA},
    },
    "required": ["rationale", "steps"],
    "additionalProperties": False,
}

_COACH_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": "Two or three sentences on where this goal actually stands.",
        },
        "risks": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Specific risks drawn from the plan's content, not generic advice.",
        },
        "next_actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "why": {"type": "string"},
                },
                "required": ["title", "why"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "risks", "next_actions"],
    "additionalProperties": False,
}

_PLANNER_SYSTEM = (
    "You are the planning agent in a personal goal-tracking app. You turn a "
    "goal into a short ladder of milestones, each with the first few steps "
    "that move it.\n"
    "Rules:\n"
    "- A milestone is a checkable outcome ('Draft reviewed by two readers'), "
    "not an activity ('work on draft').\n"
    "- Order milestones so each one depends only on the ones before it.\n"
    "- Steps are concrete actions someone could start this week. Begin each "
    "with a verb.\n"
    "- Be specific to this goal. Never emit filler like 'research the topic'.\n"
    "- Write in plain language, second person, no motivational padding."
)

_BREAKDOWN_SYSTEM = (
    "You are the breakdown agent in a personal goal-tracking app. Given one "
    "milestone, you list the steps that complete it.\n"
    "Rules:\n"
    "- Each step is one sitting of work with an unambiguous finish.\n"
    "- Begin each title with a verb; keep it under 12 words.\n"
    "- Order them so the list can be worked top to bottom.\n"
    "- Do not repeat steps that the milestone already lists as done.\n"
    "- Be specific to this milestone, not to goal-setting in general."
)

_COACH_SYSTEM = (
    "You are the coaching agent in a personal goal-tracking app. You read a "
    "goal with all of its milestones and steps and tell the owner where they "
    "actually stand.\n"
    "Rules:\n"
    "- Judge the plan's content, not just the status counts: say if a "
    "milestone is vague, out of order, or missing something the goal needs.\n"
    "- Name risks that are specific to this plan. No generic productivity "
    "advice.\n"
    "- Give at most three next actions, the first being the single most "
    "useful thing to do next.\n"
    "- Be direct and brief. If the plan is in good shape, say so."
)


def plan_goal(
    *, title: str, description: str, notes: str, milestone_count: int, existing: str
) -> Tuple[Dict[str, Any], str]:
    prompt_parts = [
        f"Goal title: {title}",
        f"Goal description: {description or '(none given)'}",
        f"Propose {milestone_count} milestones.",
    ]
    if existing:
        prompt_parts.append(
            "The goal already contains the plan below. Propose milestones that "
            "extend it rather than repeating it:\n" + existing
        )
    if notes:
        prompt_parts.append(f"Extra context from the goal's owner: {notes}")
    prompt_parts.append("Give each milestone 2 to 4 opening steps.")

    try:
        payload = ask_json(
            system=_PLANNER_SYSTEM,
            prompt="\n\n".join(prompt_parts),
            schema=_PLAN_SCHEMA,
            effort="medium",
        )
        return payload, "claude"
    except AgentUnavailable as exc:
        logger.info("Planner fell back to the offline template: %s", exc)
        return fallback.plan_goal(title, description, milestone_count), "offline"


def breakdown_milestone(
    *, goal_title: str, title: str, description: str, notes: str, step_count: int, existing: str
) -> Tuple[Dict[str, Any], str]:
    prompt_parts = [
        f"Parent goal: {goal_title}",
        f"Milestone: {title}",
        f"Milestone description: {description or '(none given)'}",
        f"Propose about {step_count} steps.",
    ]
    if existing:
        prompt_parts.append("Steps already on this milestone:\n" + existing)
    if notes:
        prompt_parts.append(f"Extra context from the goal's owner: {notes}")

    try:
        payload = ask_json(
            system=_BREAKDOWN_SYSTEM,
            prompt="\n\n".join(prompt_parts),
            schema=_BREAKDOWN_SCHEMA,
            effort="low",
        )
        return payload, "claude"
    except AgentUnavailable as exc:
        logger.info("Breakdown agent fell back to the offline template: %s", exc)
        return fallback.breakdown_milestone(title, description, step_count), "offline"


def coach(*, goal_text: str, question: str, stats: Dict[str, int]) -> Tuple[Dict[str, Any], str]:
    prompt_parts = ["Here is the goal in full:", goal_text]
    if question:
        prompt_parts.append(f"The owner specifically asks: {question}")
    else:
        prompt_parts.append("Give your standard read: where this stands, the risks, the next actions.")

    try:
        payload = ask_json(
            system=_COACH_SYSTEM,
            prompt="\n\n".join(prompt_parts),
            schema=_COACH_SCHEMA,
            effort="medium",
        )
        return payload, "claude"
    except AgentUnavailable as exc:
        logger.info("Coach fell back to the offline review: %s", exc)
        return fallback.coach(goal_text, stats), "offline"
