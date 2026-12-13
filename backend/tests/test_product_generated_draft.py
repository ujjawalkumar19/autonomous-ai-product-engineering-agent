from test_api import client, token
from app.main import app
from app.database import get_db
from app.models import User


def test_generated_product_draft_preserves_versions_and_requires_role(client, monkeypatch):
    manager = token(client, "org1", "reviewer@example.com")
    requester = token(client, "org1", "a@example.com")
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u3").role = "product_manager"; session.commit()
    finally:
        session.close()
    issue = client.post("/conversations", headers=requester, json={"content": "Improve reporting"}).json()["issue_id"]
    doc = client.post(f"/issues/{issue}/product-documents", headers=manager, json={"title": "Reporting"}).json()["id"]
    monkeypatch.setattr("app.product_api.suggest_draft", lambda *_: {"content": {"title": "Generated suggestion", "business_problem": "Reported issue"}, "review_gaps": ["goals"]})
    endpoint = f"/product-documents/{doc}/generate-draft"
    assert client.post(endpoint, headers=requester, json={"expected_version": 1}).status_code == 403
    assert client.post(endpoint, headers=manager, json={"expected_version": 1}).json()["version"] == 2
    assert client.post(endpoint, headers=manager, json={"expected_version": 1}).status_code == 409
    document = client.get(f"/product-documents/{doc}", headers=manager).json()
    assert document["status"] == "draft" and len(document["versions"]) == 2
    assert any(event["type"] == "draft.generated" for event in document["events"])


def test_classification_automatically_generates_reviewable_draft(client, monkeypatch):
    from app.llm import ExtractedFact, Extraction
    from app.classification import ClassificationHypothesis, SearchPlan
    manager = token(client, "org1", "reviewer@example.com")
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u3").role = "product_manager"; session.commit()
    finally:
        session.close()
    request = client.post("/conversations", headers=manager, json={"content": "Managers need report downloads"}).json()
    monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="clarify_product_request", facts=[ExtractedFact(key="objective", value="Download reports", kind="claim"), ExtractedFact(key="affected_users", value="Managers", kind="claim"), ExtractedFact(key="desired_outcome", value="Reports available offline", kind="claim")], unknown=[]))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="reports", reason="Find existing capability"))
    monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="new_feature", explanation="New capability requested", supporting_evidence=[evidence[0]["id"]], missing_evidence=[], recommended_action="Product review", possible_duplicate_ids=[]))
    monkeypatch.setattr("app.product_api.suggest_draft", lambda *_: {"content": {"title": "Reports", "business_problem": "Managers need downloads"}, "review_gaps": ["goals"]})
    result = client.post(f"/conversations/{request['id']}/workflow-runs", headers=manager).json()["outcome"]
    assert result["product_generation"]["status"] == "draft_generated"
    document = client.get(f"/product-documents/{result['classification']['document_id']}", headers=manager).json()
    assert document["version"] == 2 and document["status"] == "draft"
    assert client.post(f"/product-documents/{document['id']}/ticket-drafts", headers=manager).status_code == 409


def test_generation_failure_does_not_replace_draft(client, monkeypatch):
    from fastapi import HTTPException
    manager = token(client, "org1", "reviewer@example.com")
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u3").role = "product_manager"; session.commit()
    finally:
        session.close()
    issue = client.post("/conversations", headers=manager, json={"content": "Need reports"}).json()["issue_id"]
    doc = client.post(f"/issues/{issue}/product-documents", headers=manager, json={"title": "Reports"}).json()["id"]
    def unavailable(*_):
        raise HTTPException(503, "Draft generation unavailable")
    monkeypatch.setattr("app.product_api.suggest_draft", unavailable)
    assert client.post(f"/product-documents/{doc}/generate-draft", headers=manager, json={"expected_version": 1}).status_code == 503
    assert client.get(f"/product-documents/{doc}", headers=manager).json()["version"] == 1
