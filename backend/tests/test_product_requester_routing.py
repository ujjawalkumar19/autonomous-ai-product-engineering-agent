import os
os.environ.setdefault("JWT_SECRET", "test-secret-key-long-enough-for-hmac")

from app.database import get_db
from app.main import app
from app.models import User
from app.classification import ClassificationHypothesis, SearchPlan
from app.llm import ExtractedFact, Extraction
from test_api import client, token


def test_requester_feature_notifies_product_manager_once(client, monkeypatch):
    requester = token(client, "org1", "a@example.com")
    manager = token(client, "org1", "reviewer@example.com")
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u3").role = "product_manager"
        session.commit()
    finally:
        session.close()
    request = client.post("/conversations", headers=requester, json={"content": "Add exports for managers"}).json()
    monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="clarify_product_request", facts=[ExtractedFact(key="objective", value="Export reports", kind="claim"), ExtractedFact(key="affected_users", value="Managers", kind="claim"), ExtractedFact(key="desired_outcome", value="Download reports", kind="claim")], unknown=[]))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="export", reason="Find context"))
    monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="new_feature", explanation="Requested capability", supporting_evidence=[evidence[0]["id"]], missing_evidence=[], recommended_action="Product review", possible_duplicate_ids=[]))
    endpoint = f"/conversations/{request['id']}/workflow-runs"
    for _ in range(2):
        result = client.post(endpoint, headers=requester).json()
        assert result["outcome"]["classification"]["route_status"] == "product_review_requested"
    notices = client.get("/notifications", headers=manager).json()
    assert len([notice for notice in notices if notice["issue_id"] == request["issue_id"]]) == 1
    assert client.get(f"/issues/{request['issue_id']}/product-documents", headers=manager).json() == []
