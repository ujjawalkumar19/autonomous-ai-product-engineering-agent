from test_api import client, token
from app.database import get_db
from app.main import app
from app.models import WorkflowRun


def test_candidate_requires_staff_confirmation_and_same_organisation(client):
    requester = token(client, "org1", "a@example.com")
    engineer = token(client, "org1", "reviewer@example.com")
    other = token(client, "org2", "b@example.com")
    original = client.post("/conversations", headers=requester, json={"content": "Calling issue"}).json()
    duplicate = client.post("/conversations", headers=requester, json={"content": "Similar calling issue"}).json()
    unrelated = client.post("/conversations", headers=other, json={"content": "Other organisation"}).json()
    session = next(app.dependency_overrides[get_db]())
    try:
        run = WorkflowRun(organisation_id="org1", issue_id=duplicate["issue_id"], conversation_id=duplicate["id"], requested_by="u1", status="completed", outcome={"classification": {"possible_duplicate_ids": [original["issue_id"], unrelated["issue_id"]]}})
        session.add(run); session.commit(); run_id = run.id
    finally:
        session.close()
    endpoint = f"/issues/{duplicate['issue_id']}/duplicates"
    body = {"original_issue_id": original["issue_id"], "workflow_run_id": run_id, "evidence": "Same component and symptoms"}
    assert client.post(endpoint, headers=requester, json=body).status_code == 403
    assert client.post(endpoint, headers=engineer, json={**body, "original_issue_id": unrelated["issue_id"]}).status_code == 404
    first = client.post(endpoint, headers=engineer, json=body)
    assert first.status_code == 201
    assert client.post(endpoint, headers=engineer, json=body).json()["id"] == first.json()["id"]
    assert len(client.get(endpoint, headers=requester).json()) == 1
    assert client.get(f"/issues/{duplicate['issue_id']}/ownership", headers=requester).json()["status"] == "gathering"
