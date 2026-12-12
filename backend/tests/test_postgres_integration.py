"""Opt-in PostgreSQL integration using a rolled-back transaction."""
import os
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.skipif(os.getenv("RUN_POSTGRES_TESTS") != "1", reason="Requires an explicitly configured PostgreSQL integration database")


def test_postgres_conversation_to_classification(monkeypatch):
    from datetime import timedelta
    from app.classification import ClassificationHypothesis, SearchPlan
    from app.database import engine, get_db
    from app.llm import ExtractedFact, Extraction
    from app.main import app, passwords
    from app.models import Organisation, User, WorkflowRun, now

    assert engine.dialect.name == "postgresql"
    conn = engine.connect()
    transaction = conn.begin()
    sessions = sessionmaker(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
    org_id = str(uuid4())
    try:
        with sessions.begin() as db:
            db.add(Organisation(id=org_id, name="Integration test"))
            db.add(User(id=str(uuid4()), organisation_id=org_id, email="integration@example.test", password_hash=passwords.hash("integration-test-password"), role="requester"))
        def override():
            with sessions() as db:
                yield db
        app.dependency_overrides[get_db] = override
        monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="investigate", facts=[ExtractedFact(key="objective", value="Restore dashboard", kind="claim"), ExtractedFact(key="affected_component", value="Dashboard", kind="claim"), ExtractedFact(key="observed_behavior", value="Empty", kind="claim")], unknown=[]))
        monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="dashboard", reason="Find history"))
        monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="bug", explanation="Reported unexpected behaviour", supporting_evidence=[evidence[0]["id"]], missing_evidence=["Reproduction"], recommended_action="Investigate", possible_duplicate_ids=[]))
        with TestClient(app) as client:
            login = client.post("/auth/login", json={"organisation_id": org_id, "email": "integration@example.test", "password": "integration-test-password"})
            assert login.status_code == 200
            headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            request = client.post("/conversations", headers=headers, json={"content": "Dashboard is empty"})
            assert request.status_code == 201
            created = request.json()
            result = client.post(f"/conversations/{created['id']}/workflow-runs", headers=headers)
            assert result.status_code == 201
            assert result.json()["outcome"]["classification"]["category"] == "bug"
            assert result.json()["outcome"]["tool_execution"]["status"] == "completed"
            assert client.get(f"/issues/{created['issue_id']}/workflow-runs", headers=headers).json()[0]["status"] == "completed"
            investigation_id = result.json()["outcome"]["classification"]["investigation_id"]
            investigation = client.get(f"/investigations/{investigation_id}", headers=headers).json()
            assert investigation["status"] == "awaiting_investigation"
            assert investigation["events"][0]["details"]["context"]["issue_id"] == created["issue_id"]
            with sessions.begin() as db:
                actor = db.query(User).filter(User.organisation_id == org_id).one()
                actor.role = "admin"
                interrupted = WorkflowRun(organisation_id=org_id, issue_id=created["issue_id"], conversation_id=created["id"], requested_by=actor.id, status="running", outcome={"saved": "evidence"}, updated_at=now() - timedelta(minutes=31))
                db.add(interrupted); db.flush(); interrupted_id = interrupted.id
            assert client.post(f"/workflow-runs/{interrupted_id}/recover-interrupted", headers=headers).json()["status"] == "escalated"
            assert client.post(f"/workflow-runs/{interrupted_id}/recover-interrupted", headers=headers).status_code == 409
            assert any(r["id"] == interrupted_id and r["outcome"]["saved"] == "evidence" for r in client.get(f"/issues/{created['issue_id']}/workflow-runs", headers=headers).json())
    finally:
        app.dependency_overrides.clear()
        transaction.rollback()
        conn.close()
