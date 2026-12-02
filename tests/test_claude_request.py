"""Verify the exact request the agent layer sends to the Messages API.

The SDK is pointed at a throwaway local HTTP server, so this checks the
request shape and response handling without any credentials or network.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import anthropic
import pytest

from app.agents import client as agent_client

CANNED = {
    "id": "msg_test",
    "type": "message",
    "role": "assistant",
    "model": "claude-opus-5-5",
    "stop_reason": "end_turn",
    "stop_sequence": None,
    "content": [{"type": "text", "text": '{"rationale": "ok", "milestones": []}'}],
    "usage": {"input_tokens": 10, "output_tokens": 5},
}


@pytest.fixture()
def recording_api():
    """A local stand-in for api.anthropic.com that records the request body."""
    received = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            received["path"] = self.path
            received["body"] = json.loads(self.rfile.read(length) or b"{}")
            received["beta_header"] = self.headers.get("anthropic-beta", "")
            payload = json.dumps(CANNED).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", received
    finally:
        server.shutdown()
        server.server_close()


def test_ask_json_sends_the_expected_request(monkeypatch, recording_api):
    base_url, received = recording_api
    monkeypatch.setattr(agent_client, "ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(agent_client, "MODEL", "claude-opus-5-5")
    monkeypatch.setattr(
        agent_client,
        "_get_client",
        lambda: anthropic.Anthropic(api_key="test-key", base_url=base_url, max_retries=0),
    )

    schema = {
        "type": "object",
        "properties": {"rationale": {"type": "string"}},
        "required": ["rationale"],
        "additionalProperties": False,
    }
    result = agent_client.ask_json(
        system="You plan goals.", prompt="Plan this goal.", schema=schema, effort="medium"
    )
    assert result == {"rationale": "ok", "milestones": []}

    body = received["body"]
    assert received["path"].endswith("/v1/messages")
    assert body["model"] == "claude-opus-5-5"
    assert body["system"] == "You plan goals."
    assert body["messages"] == [{"role": "user", "content": "Plan this goal."}]
    # Structured output: the schema is sent so the reply is always parseable JSON.
    assert body["output_config"]["format"] == {"type": "json_schema", "schema": schema}
    assert body["output_config"]["effort"] == "medium"
    # Refusal fallbacks are opted into, so a declined request reroutes
    # server-side instead of failing.
    assert body["fallbacks"] == "default"
    assert agent_client.FALLBACK_BETA in received["beta_header"]
    # No deprecated thinking budget, and no sampling params removed in 2026.
    assert "budget_tokens" not in json.dumps(body)
    assert "temperature" not in body


def test_api_errors_become_agent_unavailable(monkeypatch):
    """A failing API call must degrade to the offline planner, not a 500."""
    monkeypatch.setattr(agent_client, "ANTHROPIC_API_KEY", "test-key")

    class _Messages:
        def create(self, **_kwargs):
            raise anthropic.APIConnectionError(request=None)

    class _FakeClient:
        beta = type("Beta", (), {"messages": _Messages()})()

    monkeypatch.setattr(agent_client, "_get_client", lambda: _FakeClient())
    with pytest.raises(agent_client.AgentUnavailable, match="could not reach"):
        agent_client.ask_json(system="s", prompt="p", schema={"type": "object"})
