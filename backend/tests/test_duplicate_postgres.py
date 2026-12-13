"""Controlled duplicate confirmation using PostgreSQL and rolled-back data."""
import os
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.skipif(os.getenv("RUN_POSTGRES_TESTS") != "1", reason="Requires PostgreSQL")


def test_duplicate_confirmation_is_scoped_and_idempotent():
    from app.database import engine, get_db
    from app.main import app, passwords
    from app.models import Organisation, User, WorkflowRun
    assert engine.dialect.name == "postgresql"
    conn = engine.connect(); transaction = conn.begin()
    sessions = sessionmaker(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
    org, actor = str(uuid4()), str(uuid4())
    try:
        with sessions.begin() as db:
            db.add(Organisation(id=org, name="Duplicate evaluation")); db.flush()
            db.add(User(id=actor, organisation_id=org, email="engineer@example.test", password_hash=passwords.hash("integration-test-password"), role="engineer"))
        def override():
            with sessions() as db:
                yield db
        app.dependency_overrides[get_db] = override
        with TestClient(app) as client:
            login = client.post("/auth/login", json={"organisation_id": org, "email": "engineer@example.test", "password": "integration-test-password"})
            headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            original = client.post("/conversations", headers=headers, json={"content": "Calling failure"}).json()
            reported = client.post("/conversations", headers=headers, json={"content": "Similar calling failure"}).json()
            with sessions.begin() as db:
                run = WorkflowRun(organisation_id=org, issue_id=reported["issue_id"], conversation_id=reported["id"], requested_by=actor, status="completed", outcome={"classification": {"possible_duplicate_ids": [original["issue_id"]]}})
                db.add(run); db.flush(); run_id = run.id
            endpoint = f"/issues/{reported['issue_id']}/duplicates"
            body = {"original_issue_id": original["issue_id"], "workflow_run_id": run_id, "evidence": "Reviewed same component and symptoms"}
            first = client.post(endpoint, headers=headers, json=body)
            assert first.status_code == 201
            assert client.post(endpoint, headers=headers, json=body).json()["id"] == first.json()["id"]
            assert len(client.get(endpoint, headers=headers).json()) == 1
            assert client.get(f"/issues/{reported['issue_id']}/ownership", headers=headers).json()["status"] == "gathering"
    finally:
        app.dependency_overrides.clear(); transaction.rollback(); conn.close()
