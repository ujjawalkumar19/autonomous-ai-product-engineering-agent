"""PostgreSQL publication integration with a controlled GitHub API."""
import difflib
import hashlib
import os
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.skipif(os.getenv("RUN_POSTGRES_TESTS") != "1", reason="Requires PostgreSQL integration database")


def test_publication_persists_review_and_ownership_event(monkeypatch):
    from app.config import settings
    from app.database import engine, get_db
    from app.main import app, passwords
    from app.models import Investigation, InvestigationEvent, Issue, Organisation, User
    assert engine.dialect.name == "postgresql"
    conn = engine.connect()
    transaction = conn.begin()
    sessions = sessionmaker(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
    org, author, reviewer, issue_id, investigation_id = (str(uuid4()) for _ in range(5))
    source, candidate = "old\n", "new\n"
    diff = "".join(difflib.unified_diff(source.splitlines(keepends=True), candidate.splitlines(keepends=True), fromfile="a/app.py", tofile="b/app.py"))
    digest = hashlib.sha256(diff.encode()).hexdigest()
    try:
        with sessions.begin() as db:
            db.add(Organisation(id=org, name="Integration")); db.flush()
            db.add_all([User(id=author, organisation_id=org, email="author@example.test", password_hash=passwords.hash("integration-test-password"), role="engineer"), User(id=reviewer, organisation_id=org, email="reviewer@example.test", password_hash=passwords.hash("integration-test-password"), role="engineer")]); db.flush()
            db.add(Issue(id=issue_id, organisation_id=org, title="Fix sample", requester_id=author)); db.flush()
            db.add(Investigation(id=investigation_id, organisation_id=org, issue_id=issue_id, status="fixture_passed_review")); db.flush()
            for kind, data in [("tool.completed", {"id": "s", "action": "READ_FILE", "target": "app.py", "exit_code": 0, "output": source}), ("hypothesis.proposed", {"supporting_evidence_ids": ["s"], "explanation": "Hypothesis"}), ("repair.authorised", {"actor_id": author}), ("reproduction", {"exit_code": 1, "timed_out": False, "output": "failed"}), ("patch.proposed", {"sha256": digest, "diff": diff, "number": 1, "reasoning": "Fix"}), ("patch.tested", {"sha256": digest, "number": 1, "exit_code": 0, "timed_out": False, "output": "passed"}), ("repair.completed", {"status": "fixture_passed", "sha256": digest, "diff": diff})]:
                db.add(InvestigationEvent(investigation_id=investigation_id, event_type=kind, details=data)); db.flush()
        def override():
            with sessions() as db:
                yield db
        app.dependency_overrides[get_db] = override
        monkeypatch.setattr(settings, "github_allowed_repository", "example/fixture")
        monkeypatch.setattr(settings, "github_base_branch", "main")
        monkeypatch.setattr(settings, "github_token", "controlled-test-token")
        class Client:
            def __init__(self, *_): pass
            def ref(self, _): return "a" * 40
            def publish(self, **_): return {"commit_sha": "b" * 40, "pr_number": 5, "pr_url": "https://github.com/example/fixture/pull/5", "pr_state": "open", "pr_merged": False}
            def close(self): pass
        monkeypatch.setattr("app.publication_api.GitHubClient", Client)
        with TestClient(app) as client:
            def login(email):
                r = client.post("/auth/login", json={"organisation_id": org, "email": email, "password": "integration-test-password"})
                return {"Authorization": "Bearer " + r.json()["access_token"]}
            author_headers, reviewer_headers = login("author@example.test"), login("reviewer@example.test")
            base = f"/investigations/{investigation_id}/publications"
            publication = client.post(base, headers=author_headers).json()["id"]
            assert client.post(f"{base}/{publication}/approve", headers=reviewer_headers, json={"independently_verified": True, "note": "Independently validated"}).status_code == 200
            assert client.post(f"{base}/{publication}/publish", headers=author_headers).json()["status"] == "published"
            assert client.get(base, headers=reviewer_headers).json()[0]["pr_number"] == 5
            assert any("pull request" in item["message"] for item in client.get("/notifications", headers=author_headers).json())
    finally:
        app.dependency_overrides.clear()
        transaction.rollback()
        conn.close()
