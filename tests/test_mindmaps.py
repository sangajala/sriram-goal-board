"""Mind map API: save, load, validation, ownership, and cleanup."""

import pytest


@pytest.fixture()
def tree(client, auth):
    """A goal with one milestone and one step, plus the auth header."""
    goal_id = client.post(
        "/api/goals", headers=auth, json={"title": "Launch the shop"}
    ).json()["id"]
    milestone_id = client.post(
        f"/api/goals/{goal_id}/milestones", headers=auth, json={"title": "Pick a supplier"}
    ).json()["id"]
    step_id = client.post(
        f"/api/milestones/{milestone_id}/steps", headers=auth, json={"title": "Shortlist three"}
    ).json()["id"]
    return {"auth": auth, "goal": goal_id, "milestone": milestone_id, "step": step_id}


def canvas(n=2):
    nodes = [
        {"id": f"n{i}", "text": f"Node {i}", "x": i * 10.0, "y": i * 5.0, "color": "slate"}
        for i in range(n)
    ]
    edges = [{"source": "n0", "target": f"n{i}"} for i in range(1, n)]
    return {"nodes": nodes, "edges": edges}


def test_item_without_a_map_returns_an_empty_canvas(client, tree):
    response = client.get(f"/api/mindmaps/goal/{tree['goal']}", headers=tree["auth"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["canvas"] == {"nodes": [], "edges": []}
    assert body["entity_title"] == "Launch the shop"
    assert body["updated_at"] == ""


@pytest.mark.parametrize("kind", ["goal", "milestone", "step"])
def test_a_map_can_be_saved_against_any_item(client, tree, kind):
    entity_id = tree[kind]
    saved = client.put(
        f"/api/mindmaps/{kind}/{entity_id}",
        headers=tree["auth"],
        json={"title": "My map", "canvas": canvas(3)},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["updated_at"]

    reloaded = client.get(f"/api/mindmaps/{kind}/{entity_id}", headers=tree["auth"]).json()
    assert reloaded["title"] == "My map"
    assert len(reloaded["canvas"]["nodes"]) == 3
    assert len(reloaded["canvas"]["edges"]) == 2
    # Node geometry and colour survive the round trip.
    assert reloaded["canvas"]["nodes"][1]["x"] == 10.0
    assert reloaded["canvas"]["nodes"][1]["color"] == "slate"


def test_saving_twice_updates_rather_than_duplicating(client, tree):
    url = f"/api/mindmaps/goal/{tree['goal']}"
    client.put(url, headers=tree["auth"], json={"title": "First", "canvas": canvas(2)})
    client.put(url, headers=tree["auth"], json={"title": "Second", "canvas": canvas(5)})

    reloaded = client.get(url, headers=tree["auth"]).json()
    assert reloaded["title"] == "Second"
    assert len(reloaded["canvas"]["nodes"]) == 5

    listed = client.get("/api/mindmaps", headers=tree["auth"]).json()
    assert len(listed) == 1
    assert listed[0]["node_count"] == 5


def test_listing_covers_every_item_type(client, tree):
    for kind in ("goal", "milestone", "step"):
        client.put(
            f"/api/mindmaps/{kind}/{tree[kind]}",
            headers=tree["auth"],
            json={"title": kind, "canvas": canvas(2)},
        )
    listed = client.get("/api/mindmaps", headers=tree["auth"]).json()
    assert {m["entity_type"] for m in listed} == {"goal", "milestone", "step"}
    assert all(m["node_count"] == 2 for m in listed)


def test_unknown_entity_type_is_rejected(client, tree):
    response = client.get(f"/api/mindmaps/banana/{tree['goal']}", headers=tree["auth"])
    assert response.status_code == 422
    assert "entity_type" in response.text


def test_a_malformed_canvas_is_rejected(client, tree):
    url = f"/api/mindmaps/goal/{tree['goal']}"
    bad_payloads = [
        {"nodes": [{"id": "a", "text": "", "x": 0, "y": 0}], "edges": [{"source": "a", "target": "ghost"}]},
        {"nodes": [{"id": "a", "x": 0, "y": 0}, {"id": "a", "x": 1, "y": 1}], "edges": []},
        {"nodes": [{"id": "a", "x": 0, "y": 0}], "edges": [{"source": "a", "target": "a"}]},
        {"nodes": [{"id": "a", "x": 0, "y": 0, "color": "neon"}], "edges": []},
    ]
    for payload in bad_payloads:
        response = client.put(url, headers=tree["auth"], json={"title": "", "canvas": payload})
        assert response.status_code == 422, f"accepted bad canvas: {payload}"

    # Nothing was stored by any of the rejected attempts.
    assert client.get(url, headers=tree["auth"]).json()["canvas"]["nodes"] == []


def test_node_cap_is_enforced(client, tree):
    response = client.put(
        f"/api/mindmaps/goal/{tree['goal']}",
        headers=tree["auth"],
        json={"title": "", "canvas": canvas(301)},
    )
    assert response.status_code == 422
    assert "at most" in response.text


def test_maps_are_private_to_their_owner(client, tree):
    client.put(
        f"/api/mindmaps/goal/{tree['goal']}",
        headers=tree["auth"],
        json={"title": "Private", "canvas": canvas(2)},
    )
    other = client.post(
        "/api/auth/register",
        json={"email": "nosy@example.com", "name": "Nosy", "password": "nosy-password"},
    ).json()
    other_auth = {"Authorization": f"Bearer {other['token']}"}

    assert client.get(f"/api/mindmaps/goal/{tree['goal']}", headers=other_auth).status_code == 404
    assert client.put(
        f"/api/mindmaps/goal/{tree['goal']}",
        headers=other_auth,
        json={"title": "Hijack", "canvas": canvas(2)},
    ).status_code == 404
    assert client.delete(f"/api/mindmaps/goal/{tree['goal']}", headers=other_auth).status_code == 404
    assert client.get("/api/mindmaps", headers=other_auth).json() == []


def test_a_map_can_be_deleted(client, tree):
    url = f"/api/mindmaps/step/{tree['step']}"
    client.put(url, headers=tree["auth"], json={"title": "", "canvas": canvas(2)})
    assert client.delete(url, headers=tree["auth"]).status_code == 204
    # Gone, but the item itself still has an (empty) canvas endpoint.
    assert client.delete(url, headers=tree["auth"]).status_code == 404
    assert client.get(url, headers=tree["auth"]).json()["canvas"]["nodes"] == []


def test_deleting_a_step_removes_its_map(client, tree):
    client.put(
        f"/api/mindmaps/step/{tree['step']}",
        headers=tree["auth"],
        json={"title": "", "canvas": canvas(2)},
    )
    client.delete(f"/api/steps/{tree['step']}", headers=tree["auth"])
    assert client.get("/api/mindmaps", headers=tree["auth"]).json() == []


def test_deleting_a_milestone_removes_its_map_and_its_steps_maps(client, tree):
    for kind in ("milestone", "step"):
        client.put(
            f"/api/mindmaps/{kind}/{tree[kind]}",
            headers=tree["auth"],
            json={"title": "", "canvas": canvas(2)},
        )
    client.delete(f"/api/milestones/{tree['milestone']}", headers=tree["auth"])
    assert client.get("/api/mindmaps", headers=tree["auth"]).json() == []


def test_deleting_a_goal_removes_every_map_beneath_it(client, tree):
    for kind in ("goal", "milestone", "step"):
        client.put(
            f"/api/mindmaps/{kind}/{tree[kind]}",
            headers=tree["auth"],
            json={"title": "", "canvas": canvas(2)},
        )
    assert len(client.get("/api/mindmaps", headers=tree["auth"]).json()) == 3

    client.delete(f"/api/goals/{tree['goal']}", headers=tree["auth"])
    assert client.get("/api/mindmaps", headers=tree["auth"]).json() == []


def test_mind_maps_require_authentication(client, tree):
    assert client.get("/api/mindmaps").status_code == 401
    assert client.get(f"/api/mindmaps/goal/{tree['goal']}").status_code == 401
