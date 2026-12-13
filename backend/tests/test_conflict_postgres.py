"""Controlled-model conflict scenario against PostgreSQL; test data rolls back."""
import os
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.skipif(os.getenv("RUN_POSTGRES_TESTS") != "1", reason="Requires PostgreSQL")


def test_conflicting_requirements_persist_and_block_review(monkeypatch):
    from app.database import engine, get_db
    from app.main import app, passwords
    from app.models import Organisation, User
    from app.product_conflicts import ConflictProposal, ConflictProposals
    assert engine.dialect.name == "postgresql"
    conn = engine.connect(); transaction = conn.begin()
    sessions = sessionmaker(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
    org, actor = str(uuid4()), str(uuid4())
    try:
        with sessions.begin() as db:
            db.add(Organisation(id=org, name="Conflict evaluation")); db.flush()
            db.add_all([User(id=actor, organisation_id=org, email="manager@example.test", password_hash=passwords.hash("integration-test-password"), role="product_manager"), User(id=str(uuid4()), organisation_id=org, email="reviewer@example.test", password_hash=passwords.hash("integration-test-password"), role="product_manager")])
        def override():
            with sessions() as db:
                yield db
        app.dependency_overrides[get_db] = override
        with TestClient(app) as client:
            login = client.post("/auth/login", json={"organisation_id": org, "email": "manager@example.test", "password": "integration-test-password"})
            headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            created = client.post("/conversations", headers=headers, json={"content": "All agents may download reports"}).json()
            client.post(f"/conversations/{created['id']}/messages", headers=headers, json={"content": "Only managers may download reports"})
            messages = client.get(f"/conversations/{created['id']}", headers=headers).json()["messages"]
            content = {"title": "Reporting", "business_problem": "Access conflict", "stakeholders": ["Agents", "Managers"], "goals": ["Set access"], "proposed_solution": "Role-based access", "alternatives": ["Manual delivery"], "functional_requirements": [{"id": "FR1", "description": "Enforce access", "acceptance_criteria": ["Unauthorized users are denied"]}]}
            doc = client.post(f"/issues/{created['issue_id']}/product-documents", headers=headers, json=content).json()["id"]
            monkeypatch.setattr("app.product_conflicts.detect", lambda _: ConflictProposals(conflicts=[ConflictProposal(message_a=messages[0]["id"], message_b=messages[1]["id"], section="Permissions", explanation="Conflicting access scope")]))
            assert client.post(f"/product-documents/{doc}/detect-conflicts", headers=headers).json()["created"] == 1
            assert client.post(f"/product-documents/{doc}/detect-conflicts", headers=headers).json()["created"] == 0
            assert "unresolved_conflicts" in client.post(f"/product-documents/{doc}/submit", headers=headers).json()["detail"]["gaps"]
            saved = client.get(f"/product-documents/{doc}", headers=headers).json()["conflicts"][0]
            assert saved["statement_a"] == messages[0]["content"] and saved["statement_b"] == messages[1]["content"]
            assert client.post(f"/product-documents/{doc}/conflicts/{saved['id']}/resolve", headers=headers, json={"resolution": "Only managers may download reports"}).status_code == 200
            assert "conflict_resolution_requires_new_version" in client.post(f"/product-documents/{doc}/submit", headers=headers).json()["detail"]["gaps"]
            content["proposed_solution"] = "Only managers may download reports"
            assert client.put(f"/product-documents/{doc}/versions", headers=headers, json={"content": content, "change_reason": "Apply stakeholder resolution", "expected_version": 1}).status_code == 201
            assert client.post(f"/product-documents/{doc}/submit", headers=headers).status_code == 200
            reviewer_token = client.post("/auth/login", json={"organisation_id": org, "email": "reviewer@example.test", "password": "integration-test-password"}).json()["access_token"]
            reviewed = client.post(f"/product-documents/{doc}/review", headers={"Authorization": "Bearer " + reviewer_token}, json={"expected_version": 2, "decision": "approved", "comment": "Reviewed resolution"})
            assert reviewed.status_code == 200
            final = client.get(f"/product-documents/{doc}", headers=headers).json()
            assert final["status"] == "approved" and final["conflicts"][0]["status"] == "resolved"
    finally:
        app.dependency_overrides.clear(); transaction.rollback(); conn.close()
