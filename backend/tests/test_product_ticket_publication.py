import os
os.environ.setdefault("JWT_SECRET", "test-secret-key-long-enough-for-hmac")
import httpx
from app.database import get_db
from app.github_service import GitHubClient
from app.main import app
from app.models import User
from test_api import client, token


def test_issue_retry_finds_existing_github_issue():
    created = []
    def handle(request):
        if request.method == "GET":
            return httpx.Response(200, json=created)
        import json
        payload = json.loads(request.content)
        issue = {"number": 42, "html_url": "https://github.com/org/repo/issues/42", "body": payload["body"]}
        created.append(issue)
        return httpx.Response(201, json=issue)
    github = GitHubClient("test-token", "org/repo", "main", transport=httpx.MockTransport(handle))
    args = {"marker": "agent-ticket:00000000-0000-0000-0000-000000000001", "title": "Test", "body": "Acceptance criteria"}
    assert github.publish_issue(**args)["number"] == 42
    assert github.publish_issue(**args)["number"] == 42
    assert len(created) == 1
    github.close()


def test_publication_requires_approval_and_is_persisted(client, monkeypatch):
    author = token(client, "org1", "a@example.com")
    reviewer = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=author, json={"content": "Improve reporting"}).json()["issue_id"]
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u1").role = "product_manager"
        session.get(User, "u3").role = "admin"
        session.commit()
    finally:
        session.close()
    content = {"title": "Report", "business_problem": "Reports unavailable", "stakeholders": ["Managers"], "goals": ["Reporting"], "proposed_solution": "Access", "alternatives": ["Manual"], "functional_requirements": [{"id": "FR1", "description": "View reports", "acceptance_criteria": ["Report is visible"]}]}
    doc = client.post(f"/issues/{issue}/product-documents", headers=author, json=content).json()["id"]
    assert client.post(f"/product-documents/{doc}/submit", headers=author).status_code == 200
    assert client.post(f"/product-documents/{doc}/review", headers=reviewer, json={"expected_version": 1, "decision": "approved", "comment": "Reviewed"}).status_code == 200
    events = client.get(f"/issues/{issue}/ownership", headers=author).json()["events"]
    assert {"product.review_requested", "product.review_decided"}.issubset({e["type"] for e in events})
    notices = client.get("/notifications", headers=author).json()
    assert any(n["issue_id"] == issue and "approved" in n["message"] for n in notices)
    client.post(f"/product-documents/{doc}/ticket-drafts", headers=author)
    ticket = client.get(f"/product-documents/{doc}", headers=author).json()["tickets"][0]["id"]
    path = f"/product-documents/{doc}/ticket-drafts/{ticket}/publish"
    assert client.post(path, headers=author).status_code == 503
    from app.config import settings
    monkeypatch.setattr(settings, "github_token", "controlled")
    monkeypatch.setattr(settings, "github_allowed_repository", "org/repo")
    calls = []
    class FakeGitHub:
        def __init__(self, *_): pass
        def close(self): pass
        def publish_issue(self, **kwargs):
            calls.append(kwargs)
            return {"url": "https://github.com/org/repo/issues/42", "number": 42}
    monkeypatch.setattr("app.product_api.GitHubClient", FakeGitHub)
    assert client.post(path, headers=author).json()["status"] == "published"
    assert client.post(path, headers=author).json()["url"] == "https://github.com/org/repo/issues/42"
    assert len(calls) == 1
    assert client.get(f"/product-documents/{doc}", headers=author).json()["tickets"][0]["status"] == "published"
