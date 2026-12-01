"""End-to-end tests over the HTTP API, against a real temporary SQLite file."""


def test_health_reports_ai_disabled_without_a_key(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["ai_enabled"] is False


def test_register_login_and_me(client):
    created = client.post(
        "/api/auth/register",
        json={"email": "New@Example.com", "name": "New User", "password": "a-good-password"},
    )
    assert created.status_code == 201
    assert created.json()["user"]["email"] == "new@example.com"

    duplicate = client.post(
        "/api/auth/register",
        json={"email": "new@example.com", "name": "Again", "password": "a-good-password"},
    )
    assert duplicate.status_code == 409

    logged_in = client.post(
        "/api/auth/login",
        json={"email": "new@example.com", "password": "a-good-password"},
    )
    assert logged_in.status_code == 200
    token = logged_in.json()["token"]

    wrong = client.post(
        "/api/auth/login", json={"email": "new@example.com", "password": "wrong-password"}
    )
    assert wrong.status_code == 401

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["name"] == "New User"


def test_goals_require_authentication(client):
    assert client.get("/api/goals").status_code == 401
    assert client.get("/api/goals", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_full_goal_milestone_step_flow(client, auth):
    goal = client.post(
        "/api/goals",
        headers=auth,
        json={
            "title": "Run a half marathon",
            "description": "Finish under 2 hours",
            "target_date": "2027-04-01",
        },
    )
    assert goal.status_code == 201, goal.text
    goal_id = goal.json()["id"]

    milestone = client.post(
        f"/api/goals/{goal_id}/milestones",
        headers=auth,
        json={"title": "Run 10k without stopping", "description": "Base endurance"},
    )
    assert milestone.status_code == 201, milestone.text
    milestone_id = milestone.json()["id"]

    first = client.post(
        f"/api/milestones/{milestone_id}/steps",
        headers=auth,
        json={"title": "Buy proper shoes", "description": "Get gait checked"},
    )
    second = client.post(
        f"/api/milestones/{milestone_id}/steps",
        headers=auth,
        json={"title": "Run 5k three times", "description": "Easy pace"},
    )
    assert first.status_code == 201 and second.status_code == 201
    assert second.json()["position"] == 1

    # Completing one of two steps puts the goal at 50%.
    updated = client.patch(
        f"/api/steps/{first.json()['id']}", headers=auth, json={"status": "done"}
    )
    assert updated.status_code == 200, updated.text
    tree = updated.json()
    assert tree["step_count"] == 2
    assert tree["done_step_count"] == 1
    assert tree["progress"] == 50
    assert tree["milestones"][0]["steps"][0]["status"] == "done"

    # A partial update leaves the other fields alone.
    renamed = client.patch(
        f"/api/steps/{first.json()['id']}", headers=auth, json={"title": "Buy road shoes"}
    )
    step = renamed.json()["milestones"][0]["steps"][0]
    assert step["title"] == "Buy road shoes"
    assert step["description"] == "Get gait checked"
    assert step["status"] == "done"

    listed = client.get("/api/goals", headers=auth).json()
    assert len(listed) == 1
    assert listed[0]["milestone_count"] == 1


def test_invalid_status_is_rejected(client, auth):
    goal_id = client.post("/api/goals", headers=auth, json={"title": "G"}).json()["id"]
    response = client.patch(f"/api/goals/{goal_id}", headers=auth, json={"status": "almost"})
    assert response.status_code == 422


def test_deleting_a_goal_cascades(client, auth):
    goal_id = client.post("/api/goals", headers=auth, json={"title": "Temporary"}).json()["id"]
    milestone_id = client.post(
        f"/api/goals/{goal_id}/milestones", headers=auth, json={"title": "M"}
    ).json()["id"]
    client.post(f"/api/milestones/{milestone_id}/steps", headers=auth, json={"title": "S"})

    assert client.delete(f"/api/goals/{goal_id}", headers=auth).status_code == 204
    assert client.get(f"/api/goals/{goal_id}", headers=auth).status_code == 404
    # The milestone went with it, so its step endpoint is gone too.
    assert (
        client.post(
            f"/api/milestones/{milestone_id}/steps", headers=auth, json={"title": "orphan"}
        ).status_code
        == 404
    )


def test_one_user_cannot_see_anothers_goals(client, auth):
    goal_id = client.post("/api/goals", headers=auth, json={"title": "Private"}).json()["id"]

    other = client.post(
        "/api/auth/register",
        json={"email": "other@example.com", "name": "Other", "password": "another-password"},
    ).json()
    other_auth = {"Authorization": f"Bearer {other['token']}"}

    assert client.get(f"/api/goals/{goal_id}", headers=other_auth).status_code == 404
    assert client.get("/api/goals", headers=other_auth).json() == []
    assert client.delete(f"/api/goals/{goal_id}", headers=other_auth).status_code == 404


def test_agent_status_and_offline_planner(client, auth):
    status_body = client.get("/api/agents/status", headers=auth).json()
    assert status_body["ai_enabled"] is False
    assert {a["key"] for a in status_body["agents"]} == {"planner", "breakdown", "coach"}

    goal_id = client.post(
        "/api/goals", headers=auth, json={"title": "Learn to sail", "description": "Dinghy first"}
    ).json()["id"]

    plan = client.post(
        "/api/agents/plan", headers=auth, json={"goal_id": goal_id, "milestone_count": 3}
    )
    assert plan.status_code == 200, plan.text
    body = plan.json()
    # No API key in the test environment, so the offline planner answers.
    assert body["source"] == "offline"
    assert len(body["milestones"]) == 3
    assert body["milestones"][0]["steps"]

    applied = client.post(
        "/api/agents/plan/apply",
        headers=auth,
        json={"goal_id": goal_id, "milestones": body["milestones"]},
    )
    assert applied.status_code == 201, applied.text
    tree = applied.json()
    assert tree["milestone_count"] == 3
    assert tree["step_count"] == sum(len(m["steps"]) for m in body["milestones"])
    # Applied milestones keep the proposed order.
    assert [m["position"] for m in tree["milestones"]] == [0, 1, 2]


def test_offline_breakdown_and_coach(client, auth):
    goal_id = client.post("/api/goals", headers=auth, json={"title": "Ship the app"}).json()["id"]
    milestone_id = client.post(
        f"/api/goals/{goal_id}/milestones", headers=auth, json={"title": "Beta release"}
    ).json()["id"]

    breakdown = client.post(
        "/api/agents/breakdown", headers=auth, json={"milestone_id": milestone_id, "step_count": 4}
    )
    assert breakdown.status_code == 200, breakdown.text
    steps = breakdown.json()["steps"]
    assert len(steps) == 4

    applied = client.post(
        "/api/agents/breakdown/apply",
        headers=auth,
        json={"milestone_id": milestone_id, "steps": steps},
    )
    assert applied.status_code == 201
    assert applied.json()["step_count"] == 4

    coach = client.post("/api/agents/coach", headers=auth, json={"goal_id": goal_id})
    assert coach.status_code == 200, coach.text
    review = coach.json()
    assert review["source"] == "offline"
    assert review["summary"]
    assert review["risks"]
    assert review["next_actions"]


def test_agents_reject_another_users_goal(client, auth):
    goal_id = client.post("/api/goals", headers=auth, json={"title": "Mine"}).json()["id"]
    other = client.post(
        "/api/auth/register",
        json={"email": "nosy@example.com", "name": "Nosy", "password": "nosy-password"},
    ).json()
    other_auth = {"Authorization": f"Bearer {other['token']}"}

    assert (
        client.post("/api/agents/plan", headers=other_auth, json={"goal_id": goal_id}).status_code
        == 404
    )
    assert (
        client.post("/api/agents/coach", headers=other_auth, json={"goal_id": goal_id}).status_code
        == 404
    )
