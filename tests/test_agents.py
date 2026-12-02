"""Tests for the agent layer: the Claude path (mocked) and the fallback path."""

import pytest

from app.agents import client as agent_client
from app.agents import registry
from app.agents.client import AgentUnavailable


@pytest.fixture()
def fake_claude(monkeypatch):
    """Capture what the agents send and reply with a canned object."""
    calls = []

    def _ask_json(*, system, prompt, schema, effort="medium", max_tokens=8000):
        calls.append({"system": system, "prompt": prompt, "schema": schema, "effort": effort})
        return {
            "rationale": "Sequenced so each milestone unlocks the next.",
            "milestones": [
                {
                    "title": "Dinghy certification passed",
                    "description": "Hold a recognised level 1 certificate.",
                    "steps": [{"title": "Book a weekend course", "description": "Local club."}],
                }
            ],
            "steps": [{"title": "Book a weekend course", "description": "Local club."}],
            "summary": "Early but on track.",
            "risks": ["No date booked, so this can slip indefinitely."],
            "next_actions": [{"title": "Book the course", "why": "It gates everything else."}],
        }

    monkeypatch.setattr(registry, "ask_json", _ask_json)
    return calls


def test_planner_uses_claude_and_passes_the_goal_through(fake_claude):
    payload, source = registry.plan_goal(
        title="Learn to sail",
        description="Dinghy first",
        notes="I only have weekends",
        milestone_count=3,
        existing="",
    )
    assert source == "claude"
    assert payload["milestones"][0]["title"] == "Dinghy certification passed"

    sent = fake_claude[0]
    assert "Learn to sail" in sent["prompt"]
    assert "Dinghy first" in sent["prompt"]
    assert "I only have weekends" in sent["prompt"]
    assert "Propose 3 milestones" in sent["prompt"]
    # The schema must force the shape the router expects to unpack.
    assert sent["schema"]["required"] == ["rationale", "milestones"]


def test_planner_is_told_not_to_repeat_an_existing_plan(fake_claude):
    registry.plan_goal(
        title="Learn to sail",
        description="",
        notes="",
        milestone_count=2,
        existing="Milestones:\n  1. [done] Buy a boat",
    )
    assert "extend it rather than repeating it" in fake_claude[0]["prompt"]
    assert "Buy a boat" in fake_claude[0]["prompt"]


def test_breakdown_and_coach_use_claude(fake_claude):
    _, breakdown_source = registry.breakdown_milestone(
        goal_title="Learn to sail",
        title="Dinghy certification passed",
        description="",
        notes="",
        step_count=4,
        existing="- [done] Book a course",
    )
    assert breakdown_source == "claude"
    assert "Book a course" in fake_claude[0]["prompt"]

    payload, coach_source = registry.coach(
        goal_text="Goal: Learn to sail", question="Am I behind?", stats={}
    )
    assert coach_source == "claude"
    assert payload["summary"] == "Early but on track."
    assert "Am I behind?" in fake_claude[1]["prompt"]


def test_every_agent_falls_back_when_claude_is_unavailable(monkeypatch):
    def _unavailable(**_kwargs):
        raise AgentUnavailable("no credentials")

    monkeypatch.setattr(registry, "ask_json", _unavailable)

    plan, plan_source = registry.plan_goal(
        title="Learn to sail", description="", notes="", milestone_count=3, existing=""
    )
    assert plan_source == "offline"
    assert len(plan["milestones"]) == 3

    steps, steps_source = registry.breakdown_milestone(
        goal_title="g", title="m", description="", notes="", step_count=5, existing=""
    )
    assert steps_source == "offline"
    assert len(steps["steps"]) == 5

    review, review_source = registry.coach(
        goal_text="Goal: x",
        question="",
        stats={"step_count": 4, "done_step_count": 1, "blocked_count": 2, "in_progress_count": 0},
    )
    assert review_source == "offline"
    assert "2 step(s) are marked blocked" in " ".join(review["risks"])
    assert review["next_actions"][0]["title"] == "Unblock the blocked steps"


def test_ask_json_refuses_to_call_without_a_key(monkeypatch):
    monkeypatch.setattr(agent_client, "ANTHROPIC_API_KEY", "")
    with pytest.raises(AgentUnavailable, match="ANTHROPIC_API_KEY"):
        agent_client.ask_json(system="s", prompt="p", schema={"type": "object"})


def test_ask_json_handles_a_refusal_and_bad_json(monkeypatch):
    class _Block:
        type = "text"

        def __init__(self, text):
            self.text = text

    class _Response:
        def __init__(self, stop_reason, text):
            self.stop_reason = stop_reason
            self.content = [_Block(text)]

    monkeypatch.setattr(agent_client, "ANTHROPIC_API_KEY", "test-key")
    responses = iter(
        [
            _Response("refusal", ""),
            _Response("end_turn", "not json at all"),
            _Response("end_turn", '{"ok": true}'),
        ]
    )

    class _Messages:
        def create(self, **_kwargs):
            return next(responses)

    class _FakeClient:
        beta = type("Beta", (), {"messages": _Messages()})()

    monkeypatch.setattr(agent_client, "_get_client", lambda: _FakeClient())

    with pytest.raises(AgentUnavailable, match="declined"):
        agent_client.ask_json(system="s", prompt="p", schema={"type": "object"})
    with pytest.raises(AgentUnavailable, match="malformed JSON"):
        agent_client.ask_json(system="s", prompt="p", schema={"type": "object"})
    assert agent_client.ask_json(system="s", prompt="p", schema={"type": "object"}) == {"ok": True}
