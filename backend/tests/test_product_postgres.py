"""Controlled-model product routing against PostgreSQL, rolled back after test."""
import os
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.skipif(os.getenv("RUN_POSTGRES_TESTS") != "1", reason="Requires PostgreSQL")


def test_classification_creates_generated_product_draft(monkeypatch):
    from app.database import engine, get_db
    from app.main import app, passwords
    from app.models import Organisation, User
    from app.llm import Extraction, ExtractedFact
    from app.classification import SearchPlan, ClassificationHypothesis
    assert engine.dialect.name == "postgresql"
    conn = engine.connect(); transaction = conn.begin()
    sessions = sessionmaker(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
    org = str(uuid4())
    try:
        with sessions.begin() as db:
            db.add(Organisation(id=org, name="Product evaluation")); db.flush()
            db.add_all([User(id=str(uuid4()), organisation_id=org, email=email, password_hash=passwords.hash("integration-test-password"), role="product_manager") for email in ("pm@example.test", "reviewer@example.test")])
        def override():
            with sessions() as db:
                yield db
        app.dependency_overrides[get_db] = override
        monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="clarify_product_request", facts=[ExtractedFact(key="objective", value="Improve workflow", kind="claim"), ExtractedFact(key="affected_users", value="Agents", kind="claim"), ExtractedFact(key="desired_outcome", value="Reduce manual work", kind="claim")], unknown=[]))
        monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="workflow", reason="Find existing tools"))
        monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="enhancement", explanation="Improve workflow", supporting_evidence=[evidence[0]["id"]], missing_evidence=[], recommended_action="Product review", possible_duplicate_ids=[]))
        monkeypatch.setattr("app.product_api.suggest_draft", lambda *_: {"content": {"title": "Agent productivity", "business_problem": "Manual work", "stakeholders": ["Agents"], "goals": ["Reduce manual work"], "proposed_solution": "Assist agents", "alternatives": ["Workflow automation", "AI assistance"], "functional_requirements": [{"id": "FR1", "description": "Assist with routine work", "acceptance_criteria": ["Agents can review the suggestions"]}]}, "review_gaps": []})
        with TestClient(app) as client:
            login = client.post("/auth/login", json={"organisation_id": org, "email": "pm@example.test", "password": "integration-test-password"})
            headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            created = client.post("/conversations", headers=headers, json={"content": "We need AI to improve agent productivity"}).json()
            result = client.post(f"/conversations/{created['id']}/workflow-runs", headers=headers).json()
            assert result["outcome"]["product_generation"]["status"] == "draft_generated"
            doc = client.get(f"/product-documents/{result['outcome']['classification']['document_id']}", headers=headers).json()
            assert doc["version"] == 2 and doc["status"] == "draft"
            assert len(doc["content"]["alternatives"]) == 2
            assert client.post(f"/product-documents/{doc['id']}/ticket-drafts", headers=headers).status_code == 409
            assert client.post(f"/product-documents/{doc['id']}/submit", headers=headers).status_code == 200
            reviewer = client.post("/auth/login", json={"organisation_id": org, "email": "reviewer@example.test", "password": "integration-test-password"}).json()["access_token"]
            review_headers = {"Authorization": "Bearer " + reviewer}
            approval = {"expected_version": 2, "decision": "approved", "comment": "Reviewed by a second product manager"}
            assert client.post(f"/product-documents/{doc['id']}/review", headers=headers, json=approval).status_code == 403
            assert client.post(f"/product-documents/{doc['id']}/review", headers=review_headers, json=approval).status_code == 200
            assert client.post(f"/product-documents/{doc['id']}/ticket-drafts", headers=headers).json()["created"] == 1
            saved = client.get(f"/product-documents/{doc['id']}", headers=headers).json()
            assert saved["status"] == "approved" and len(saved["tickets"]) == 1
    finally:
        app.dependency_overrides.clear(); transaction.rollback(); conn.close()
