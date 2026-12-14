"""A requester feature is routed to staff exactly once in PostgreSQL."""
import os
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.skipif(os.getenv("RUN_POSTGRES_TESTS") != "1", reason="Requires PostgreSQL")


def test_requester_feature_routes_to_product_manager(monkeypatch):
    from app.database import engine, get_db
    from app.main import app, passwords
    from app.models import Organisation, User
    from app.llm import Extraction, ExtractedFact
    from app.classification import SearchPlan, ClassificationHypothesis
    assert engine.dialect.name == "postgresql"
    connection = engine.connect()
    transaction = connection.begin()
    sessions = sessionmaker(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint")
    org = str(uuid4())
    try:
        with sessions.begin() as db:
            db.add(Organisation(id=org, name="Requester routing"))
            db.flush()
            for email, role in [("requester@example.test", "requester"), ("manager@example.test", "product_manager")]:
                db.add(User(id=str(uuid4()), organisation_id=org, email=email, password_hash=passwords.hash("integration-test-password"), role=role))
        def override():
            with sessions() as db:
                yield db
        app.dependency_overrides[get_db] = override
        monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="clarify_product_request", facts=[ExtractedFact(key="objective", value="Export", kind="claim"), ExtractedFact(key="affected_users", value="Managers", kind="claim"), ExtractedFact(key="desired_outcome", value="Download", kind="claim")], unknown=[]))
        monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="export", reason="Find context"))
        monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="new_feature", explanation="Feature requested", supporting_evidence=[evidence[0]["id"]], missing_evidence=[], recommended_action="Product review", possible_duplicate_ids=[]))
        with TestClient(app) as client:
            def headers(email):
                result = client.post("/auth/login", json={"organisation_id": org, "email": email, "password": "integration-test-password"})
                return {"Authorization": "Bearer " + result.json()["access_token"]}
            requester, manager = headers("requester@example.test"), headers("manager@example.test")
            request = client.post("/conversations", headers=requester, json={"content": "Add export for managers"}).json()
            for _ in range(2):
                result = client.post(f"/conversations/{request['id']}/workflow-runs", headers=requester).json()
                assert result["outcome"]["classification"]["route_status"] == "product_review_requested"
            notifications = client.get("/notifications", headers=manager).json()
            assert len([n for n in notifications if n["issue_id"] == request["issue_id"]]) == 1
    finally:
        app.dependency_overrides.clear()
        transaction.rollback()
        connection.close()
