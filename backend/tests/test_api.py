import os
os.environ.setdefault("JWT_SECRET", "test-secret-key-long-enough-for-hmac")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import get_db
from app.main import app, passwords
from app.models import Base, Organisation, User


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions.begin() as db:
        db.add_all([Organisation(id="org1", name="One"), Organisation(id="org2", name="Two")])
        db.add_all([User(id="u1", organisation_id="org1", email="a@example.com", password_hash=passwords.hash("long-password"), role="requester"), User(id="u2", organisation_id="org2", email="b@example.com", password_hash=passwords.hash("long-password"), role="requester"), User(id="u3", organisation_id="org1", email="reviewer@example.com", password_hash=passwords.hash("long-password"), role="engineer")])
    def override():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    engine.dispose()


def token(client, org, email):
    r = client.post("/auth/login", json={"organisation_id": org, "email": email, "password": "long-password"})
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def test_persistence_and_organisation_isolation(client):
    a = token(client, "org1", "a@example.com")
    b = token(client, "org2", "b@example.com")
    created = client.post("/conversations", headers=a, json={"content": "Dashboard is empty"})
    assert created.status_code == 201
    cid = created.json()["id"]
    assert client.post(f"/conversations/{cid}/messages", headers=a, json={"content": "Since yesterday"}).status_code == 201
    assert len(client.get(f"/conversations/{cid}", headers=a).json()["messages"]) == 2
    assert client.get(f"/conversations/{cid}", headers=b).status_code == 404
    assert client.post(f"/conversations/{cid}/messages", headers=b, json={"content": "unauthorised"}).status_code == 404
    assert client.get("/conversations", headers=b).json() == []


def test_login_and_validation(client):
    assert client.post("/auth/login", json={"organisation_id": "org1", "email": "a@example.com", "password": "wrong"}).status_code == 401
    assert client.get("/conversations").status_code in (401, 403)
    assert client.post("/conversations", headers=token(client, "org1", "a@example.com"), json={"content": ""}).status_code == 422


def test_investigation_role_and_organisation_isolation(client):
    requester = token(client, "org1", "a@example.com")
    other = token(client, "org2", "b@example.com")
    issue_id = client.post("/conversations", headers=requester, json={"content": "Numbers are wrong"}).json()["issue_id"]
    assert client.post(f"/issues/{issue_id}/investigations", headers=requester).status_code == 403
    # Roles are read from the database on each request, not trusted from the token.
    override = app.dependency_overrides[get_db]
    session = next(override())
    try:
        session.get(User, "u1").role = "engineer"
        session.commit()
    finally:
        session.close()
    created = client.post(f"/issues/{issue_id}/investigations", headers=requester)
    assert created.status_code == 201
    investigation_id = created.json()["id"]
    result = client.get(f"/investigations/{investigation_id}", headers=requester)
    assert result.json()["events"][0]["type"] == "created"
    assert client.get(f"/investigations/{investigation_id}", headers=other).status_code == 404


def test_approval_requires_separate_authorised_reviewer_and_is_single_use(client):
    requester = token(client, "org1", "a@example.com")
    reviewer = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=requester, json={"content": "Bug"}).json()["issue_id"]
    investigation = client.post(f"/issues/{issue}/investigations", headers=reviewer).json()["id"]
    response = client.post(f"/investigations/{investigation}/approvals", headers=reviewer, json={"action": "publish_pull_request", "artifact_sha256": "a" * 64})
    approval = response.json()["id"]
    path = f"/investigations/{investigation}/approvals/{approval}/decision"
    assert client.post(path, headers=reviewer, json={"decision": "approved"}).status_code == 409
    assert client.post(path, headers=requester, json={"decision": "approved"}).status_code == 403
    override = app.dependency_overrides[get_db]
    session = next(override())
    try:
        session.get(User, "u1").role = "admin"
        session.commit()
    finally:
        session.close()
    assert client.post(path, headers=requester, json={"decision": "approved", "comment": "Reviewed"}).status_code == 200
    assert client.post(path, headers=requester, json={"decision": "rejected"}).status_code == 409
    assert client.get(f"/investigations/{investigation}", headers=requester).json()["approvals"][0]["status"] == "approved"


def test_product_versions_review_and_tenant_isolation(client):
    author = token(client, "org1", "a@example.com")
    reviewer = token(client, "org1", "reviewer@example.com")
    outsider = token(client, "org2", "b@example.com")
    issue = client.post("/conversations", headers=author, json={"content": "Improve reporting"}).json()["issue_id"]
    assert client.post(f"/issues/{issue}/product-documents", headers=author, json={"title": "Report"}).status_code == 403
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u1").role = "product_manager"
        session.get(User, "u3").role = "admin"
        session.commit()
    finally:
        session.close()
    content = {"title": "Report", "business_problem": "Reports are inaccessible", "stakeholders": ["Managers"], "goals": ["Enable reporting"], "proposed_solution": "Provide access", "alternatives": ["Manual delivery"], "functional_requirements": [{"id": "FR1", "description": "Managers can view reports", "acceptance_criteria": ["Given a manager, when opening reports, then the report appears"]}]}
    response = client.post(f"/issues/{issue}/product-documents", headers=author, json=content)
    assert response.status_code == 201
    doc = response.json()["id"]
    assert client.get(f"/product-documents/{doc}", headers=outsider).status_code == 404
    assert client.post(f"/product-documents/{doc}/submit", headers=author).status_code == 200
    review = {"expected_version": 1, "decision": "approved", "comment": "Reviewed"}
    assert client.post(f"/product-documents/{doc}/review", headers=author, json=review).status_code == 403
    assert client.post(f"/product-documents/{doc}/review", headers=reviewer, json=review).status_code == 200
    assert client.post(f"/product-documents/{doc}/ticket-drafts", headers=author).json()["created"] == 1
    assert client.post(f"/product-documents/{doc}/ticket-drafts", headers=author).json()["created"] == 0
    changed = {"expected_version": 1, "change_reason": "Clarified scope", "content": {**content, "title": "Revised report"}}
    assert client.put(f"/product-documents/{doc}/versions", headers=author, json=changed).json()["status"] == "draft"
    assert client.put(f"/product-documents/{doc}/versions", headers=author, json=changed).status_code == 409
    result = client.get(f"/product-documents/{doc}", headers=author).json()
    assert result["version"] == 2 and len(result["versions"]) == 2
    assert result["tickets"][0]["status"] == "draft" and result["tickets"][0]["external_url"] is None
    assert client.post(f"/product-documents/{doc}/ticket-drafts", headers=author).status_code == 409
    assert any(event["type"] == "review.approved" and event["version"] == 1 for event in result["events"])


def test_incomplete_product_document_cannot_enter_review(client):
    admin = token(client, "org1", "reviewer@example.com")
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u3").role = "admin"
        session.commit()
    finally:
        session.close()
    issue = client.post("/conversations", headers=admin, json={"content": "Improve productivity"}).json()["issue_id"]
    doc = client.post(f"/issues/{issue}/product-documents", headers=admin, json={"title": "Draft"}).json()["id"]
    response = client.post(f"/product-documents/{doc}/submit", headers=admin)
    assert response.status_code == 422
    assert "business_problem" in response.json()["detail"]["gaps"]


def test_stakeholder_conflict_is_preserved_and_blocks_review(client):
    admin = token(client, "org1", "reviewer@example.com")
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u3").role = "admin"
        session.commit()
    finally:
        session.close()
    issue = client.post("/conversations", headers=admin, json={"content": "Report access"}).json()["issue_id"]
    content = {"title": "Reports", "business_problem": "Access is unclear", "stakeholders": ["Agents", "Managers"], "goals": ["Clarify access"], "proposed_solution": "Role-based access", "alternatives": ["Manual sharing"], "functional_requirements": [{"id": "F1", "description": "Enforce access", "acceptance_criteria": ["Unauthorised users are denied"]}]}
    doc = client.post(f"/issues/{issue}/product-documents", headers=admin, json=content).json()["id"]
    claim = {"section": "Access", "statement_a": "All agents can download", "source_a": "Stakeholder A", "statement_b": "Only managers can download", "source_b": "Stakeholder B", "explanation": "Different access scopes"}
    conflict = client.post(f"/product-documents/{doc}/conflicts", headers=admin, json=claim).json()["id"]
    assert "unresolved_conflicts" in client.post(f"/product-documents/{doc}/submit", headers=admin).json()["detail"]["gaps"]
    assert client.post(f"/product-documents/{doc}/conflicts/{conflict}/resolve", headers=admin, json={"resolution": "Managers only"}).status_code == 200
    saved = client.get(f"/product-documents/{doc}", headers=admin).json()["conflicts"][0]
    assert saved["statement_a"] == claim["statement_a"] and saved["statement_b"] == claim["statement_b"]
    assert saved["resolution"] == "Managers only"
    assert "conflict_resolution_requires_new_version" in client.post(f"/product-documents/{doc}/submit", headers=admin).json()["detail"]["gaps"]
    revised = {**content, "proposed_solution": "Only managers may download reports"}
    assert client.put(f"/product-documents/{doc}/versions", headers=admin, json={"expected_version": 1, "change_reason": "Apply stakeholder decision", "content": revised}).status_code == 201
    assert client.post(f"/product-documents/{doc}/submit", headers=admin).status_code == 200


def test_ownership_requires_verification_and_reopens_without_losing_history(client):
    requester = token(client, "org1", "a@example.com")
    engineer = token(client, "org1", "reviewer@example.com")
    outsider = token(client, "org2", "b@example.com")
    issue = client.post("/conversations", headers=requester, json={"content": "Dashboard discrepancy"}).json()["issue_id"]
    assert client.get(f"/issues/{issue}/ownership", headers=outsider).status_code == 404
    assert client.put(f"/issues/{issue}/owner", headers=engineer, json={"owner_id": "u3"}).status_code == 200
    assert client.post(f"/issues/{issue}/transitions", headers=requester, json={"status": "in_progress", "reason": "Start"}).status_code == 403
    assert client.post(f"/issues/{issue}/transitions", headers=engineer, json={"status": "closed", "reason": "PR merged"}).status_code == 409
    assert client.post(f"/issues/{issue}/transitions", headers=engineer, json={"status": "in_progress", "reason": "Work started"}).status_code == 200
    assert client.post(f"/issues/{issue}/transitions", headers=engineer, json={"status": "verification_pending", "reason": "Ready to verify"}).status_code == 200
    assert client.post(f"/issues/{issue}/close", headers=engineer).status_code == 409
    for kind in ("technical", "business"):
        assert client.post(f"/issues/{issue}/verification", headers=engineer, json={"kind": kind, "outcome": "passed", "evidence": "Reviewed evidence"}).status_code == 201
    assert client.post(f"/issues/{issue}/verification", headers=engineer, json={"kind": "requester", "outcome": "resolved", "evidence": "Looks fixed"}).status_code == 403
    assert client.post(f"/issues/{issue}/close", headers=engineer).status_code == 409
    assert client.post(f"/issues/{issue}/verification", headers=requester, json={"kind": "requester", "outcome": "resolved", "evidence": "Looks fixed"}).status_code == 201
    assert client.post(f"/issues/{issue}/close", headers=engineer).json()["status"] == "closed"
    assert client.post(f"/issues/{issue}/reopen", headers=requester, json={"status": "reopened", "reason": "Problem returned"}).json()["cycle"] == 2
    state = client.get(f"/issues/{issue}/ownership", headers=requester).json()
    assert state["status"] == "reopened" and len(state["verifications"]) == 3
    assert any(event["type"] == "issue.closed" for event in state["events"])
    assert any(event["type"] == "issue.reopened" for event in state["events"])
    assert client.get("/notifications", headers=requester).json()
    assert all(n["issue_id"] == issue for n in client.get("/notifications", headers=engineer).json())


def test_failed_verification_reopens_and_invalidates_prior_cycle(client):
    requester = token(client, "org1", "a@example.com")
    engineer = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=requester, json={"content": "Issue"}).json()["issue_id"]
    for status in ("in_progress", "verification_pending"):
        assert client.post(f"/issues/{issue}/transitions", headers=engineer, json={"status": status, "reason": "Progress"}).status_code == 200
    result = client.post(f"/issues/{issue}/verification", headers=requester, json={"kind": "requester", "outcome": "not_resolved", "evidence": "Still wrong"})
    assert result.json() == {"status": "reopened", "cycle": 2}
    assert client.post(f"/issues/{issue}/close", headers=engineer).status_code == 409


def test_follow_up_is_persistent_deduplicated_and_delivered_once(client):
    from datetime import timedelta
    from app.follow_up_worker import process_one
    from app.models import FollowUpJob, now
    requester = token(client, "org1", "a@example.com")
    engineer = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=requester, json={"content": "Issue"}).json()["issue_id"]
    payload = {"recipient_id": "u1", "message": "Please provide an update.", "delay_minutes": 1}
    path = f"/issues/{issue}/follow-ups"
    created = client.post(path, headers=engineer, json=payload)
    assert created.status_code == 201
    assert client.post(path, headers=engineer, json=payload).status_code == 409
    assert client.post(path, headers=requester, json=payload).status_code == 403
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(FollowUpJob, created.json()["id"]).due_at = now() - timedelta(minutes=1)
        session.commit()
        assert process_one(session) is True
        assert process_one(session) is False
    finally:
        session.close()
    assert client.get(path, headers=requester).json()[0]["status"] == "delivered"
    assert [n["message"] for n in client.get("/notifications", headers=requester).json()].count(payload["message"]) == 1


def test_knowledge_review_versions_and_organisation_access(client):
    author = token(client, "org1", "reviewer@example.com")
    requester = token(client, "org1", "a@example.com")
    other = token(client, "org2", "b@example.com")
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u1").role = "product_manager"
        session.commit()
    finally:
        session.close()
    content = {"title": "Collection dashboard", "category": "bug", "visibility": "organisation", "content": "Historical mismatch in collection totals", "source_reference": "issue:123"}
    doc = client.post("/knowledge/documents", headers=author, json=content).json()["id"]
    assert client.get(f"/knowledge/documents/{doc}", headers=other).status_code == 404
    assert client.get("/knowledge/search?q=collection", headers=author).json()["results"] == []
    status = {"expected_version": 1, "status": "approved", "reason": "Reviewed"}
    assert client.post(f"/knowledge/documents/{doc}/status", headers=author, json=status).status_code == 409
    assert client.post(f"/knowledge/documents/{doc}/status", headers=requester, json=status).status_code == 200
    results = client.get("/knowledge/search?q=collection", headers=requester).json()["results"]
    assert results[0]["source_reference"] == "issue:123"
    assert client.get("/knowledge/search?q=collection", headers=other).json()["results"] == []
    revision = {"expected_version": 1, "content": "Updated collection notes", "source_reference": "issue:124", "reason": "New evidence"}
    assert client.post(f"/knowledge/documents/{doc}/versions", headers=author, json=revision).json()["status"] == "draft"
    assert client.post(f"/knowledge/documents/{doc}/versions", headers=author, json=revision).status_code == 409
    assert len(client.get(f"/knowledge/documents/{doc}", headers=author).json()["versions"]) == 2
    assert client.get("/knowledge/search?q=collection", headers=requester).json()["results"] == []


def test_knowledge_staff_visibility_and_feedback_review(client):
    staff = token(client, "org1", "reviewer@example.com")
    requester = token(client, "org1", "a@example.com")
    doc = client.post("/knowledge/documents", headers=staff, json={"title": "Policy", "category": "policy", "visibility": "staff", "content": "Internal restriction", "source_reference": "policy:1"}).json()["id"]
    assert client.get(f"/knowledge/documents/{doc}", headers=requester).status_code == 404
    data = {"original_decision": "Allowed", "correction": "Not allowed", "reason": "Policy", "evidence": "policy:1"}
    feedback = client.post(f"/knowledge/documents/{doc}/feedback", headers=staff, json=data).json()["id"]
    assert client.post(f"/knowledge/documents/{doc}/feedback/{feedback}/review", headers=staff, json={"decision": "approved"}).status_code == 409
    assert client.post(f"/knowledge/documents/{doc}/feedback/{feedback}/review", headers=requester, json={"decision": "approved"}).status_code == 403
    assert client.get("/knowledge/search?q=restriction", headers=requester).json()["results"] == []
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u1").role = "product_manager"
        session.commit()
    finally:
        session.close()
    assert client.post(f"/knowledge/documents/{doc}/feedback/{feedback}/review", headers=requester, json={"decision": "approved"}).status_code == 200
    assert client.get(f"/knowledge/documents/{doc}", headers=requester).json()["feedback"][0]["status"] == "approved"
    assert client.post(f"/knowledge/documents/{doc}/feedback/{feedback}/review", headers=requester, json={"decision": "rejected"}).status_code == 409


def test_knowledge_reports_hybrid_unavailable_without_postgres(client):
    staff = token(client, "org1", "reviewer@example.com")
    doc = client.post("/knowledge/documents", headers=staff, json={"title": "Doc", "category": "documentation", "visibility": "staff", "content": "An example", "source_reference": "doc:1"}).json()["id"]
    assert client.post(f"/knowledge/documents/{doc}/index", headers=staff).status_code == 503
    assert client.get("/knowledge/hybrid-search?q=example", headers=staff).status_code == 503
    assert client.get("/knowledge/search?q=missing", headers=staff).json()["results"] == []


def test_orchestrator_persists_real_decision_and_question(client, monkeypatch):
    from app.orchestrator import GraphOutput
    requester = token(client, "org1", "a@example.com")
    other = token(client, "org2", "b@example.com")
    created = client.post("/conversations", headers=requester, json={"content": "Dashboard is wrong"}).json()
    cid, issue = created["id"], created["issue_id"]
    def run(history, classifier=None):
        assert history[-1]["content"] == "Dashboard is wrong"
        return GraphOutput(extracted={"action": "investigate", "facts": []}, gaps=[{"key": "affected_component", "status": "missing", "required": True, "priority": 90}], decision="ASK_USER", question_key="affected_component", question="Which dashboard?")
    monkeypatch.setattr("app.orchestrator.run_gathering", run)
    assert client.post(f"/conversations/{cid}/workflow-runs", headers=other).status_code == 404
    result = client.post(f"/conversations/{cid}/workflow-runs", headers=requester).json()
    assert result["status"] == "completed"
    assert client.get(f"/conversations/{cid}", headers=requester).json()["messages"][-1]["content"] == "Which dashboard?"
    assert client.get(f"/issues/{issue}/workflow-runs", headers=requester).json()[0]["outcome"]["decision"] == "ASK_USER"
    assert any(e["type"] == "workflow.completed" for e in client.get(f"/issues/{issue}/ownership", headers=requester).json()["events"])


def test_orchestrator_records_provider_failure_without_assistant_message(client, monkeypatch):
    requester = token(client, "org1", "a@example.com")
    created = client.post("/conversations", headers=requester, json={"content": "Issue"}).json()
    def fail(_history, classifier=None):
        raise RuntimeError("sensitive provider detail")
    monkeypatch.setattr("app.orchestrator.run_gathering", fail)
    result = client.post(f"/conversations/{created['id']}/workflow-runs", headers=requester).json()
    assert result["status"] == "failed"
    assert "sensitive provider detail" not in str(result)
    assert len(client.get(f"/conversations/{created['id']}", headers=requester).json()["messages"]) == 1
    assert client.get(f"/issues/{created['issue_id']}/workflow-runs", headers=requester).json()[0]["status"] == "failed"


def test_interrupted_workflow_escalates_without_replaying(client):
    from datetime import timedelta
    from app.models import WorkflowRun, now
    requester = token(client, "org1", "a@example.com")
    engineer = token(client, "org1", "reviewer@example.com")
    created = client.post("/conversations", headers=requester, json={"content": "Problem"}).json()
    session = next(app.dependency_overrides[get_db]())
    try:
        run = WorkflowRun(organisation_id="org1", issue_id=created["issue_id"], conversation_id=created["id"], requested_by="u1", status="running", outcome={"evidence": "retained"}, updated_at=now() - timedelta(minutes=31))
        session.add(run); session.commit()
        endpoint = f"/workflow-runs/{run.id}/recover-interrupted"
        assert client.post(endpoint, headers=requester).status_code == 403
        assert client.post(endpoint, headers=engineer).json()["status"] == "escalated"
        assert client.post(endpoint, headers=engineer).status_code == 409
        recovered = client.get(f"/issues/{created['issue_id']}/workflow-runs", headers=requester).json()[0]
        assert recovered["outcome"]["evidence"] == "retained"
        assert any(e["type"] == "workflow.interrupted" for e in client.get(f"/issues/{created['issue_id']}/ownership", headers=requester).json()["events"])
    finally:
        session.close()


def test_background_investigation_retry_and_expired_lease(client, monkeypatch):
    from datetime import timedelta
    from app.config import settings
    from app.investigation_worker import process_one
    from app.models import Investigation, InvestigationJob, now
    engineer = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=engineer, json={"content": "Bug"}).json()["issue_id"]
    investigation_id = client.post(f"/issues/{issue}/investigations", headers=engineer).json()["id"]
    monkeypatch.setattr(settings, "auto_investigation_target", "collection_fixture")
    monkeypatch.setattr(settings, "auto_investigation_org_ids", "org1")
    session = next(app.dependency_overrides[get_db]())
    try:
        job = InvestigationJob(investigation_id=investigation_id, organisation_id="org1", requested_by="u3", status="pending")
        session.add(job); session.commit()
        def unavailable(investigation_id, db, user):
            db.get(Investigation, investigation_id).status = "sandbox_unavailable"; db.commit()
            return {"status": "sandbox_unavailable", "tools_executed": [{"exit_code": None}]}
        assert process_one(session, executor=unavailable)
        session.refresh(job)
        assert job.status == "pending" and job.attempts == 1
        job.status = "running"; job.lease_until = now() - timedelta(seconds=1)
        session.get(Investigation, investigation_id).status = "analysis_running"; session.commit()
        assert process_one(session, executor=lambda *_: (_ for _ in ()).throw(AssertionError("must not replay")))
        session.refresh(job)
        assert job.status == "escalated" and session.get(Investigation, investigation_id).status == "needs_review"
    finally:
        session.close()


def test_authorised_tool_execution_is_scoped_and_audited(client):
    requester = token(client, "org1", "a@example.com")
    other = token(client, "org2", "b@example.com")
    issue = client.post("/conversations", headers=requester, json={"content": "Dashboard"}).json()["issue_id"]
    path = f"/issues/{issue}/tools/knowledge_search"
    assert client.post(path, headers=other, json={"arguments": {"query": "dashboard"}}).status_code == 404
    result = client.post(path, headers=requester, json={"arguments": {"query": "dashboard"}})
    assert result.status_code == 200 and result.json() == {"mode": "lexical", "results": []}
    assert client.post(path, headers=requester, json={"arguments": {"query": "x"}}).status_code == 422
    events = client.get(f"/issues/{issue}/ownership", headers=requester).json()["events"]
    assert any(e["type"] == "tool.completed" for e in events)
    assert any(e["type"] == "tool.rejected" for e in events)


def test_intent_to_classification_reacts_to_changed_policy_evidence(client, monkeypatch):
    from app.classification import ClassificationHypothesis, SearchPlan
    from app.orchestrator import GraphOutput
    requester = token(client, "org1", "a@example.com")
    reviewer = token(client, "org1", "reviewer@example.com")
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u1").role = "product_manager"
        session.commit()
    finally:
        session.close()
    policy = client.post("/knowledge/documents", headers=reviewer, json={"title": "Calls policy", "category": "policy", "visibility": "organisation", "content": "Calls after 7 PM are intentionally restricted.", "source_reference": "policy:calling"}).json()["id"]
    assert client.post(f"/knowledge/documents/{policy}/status", headers=requester, json={"expected_version": 1, "status": "approved", "reason": "Reviewed"}).status_code == 200
    request = client.post("/conversations", headers=requester, json={"content": "Agents cannot call customers after 7 PM. Please fix this."}).json()
    monkeypatch.setattr("app.orchestrator.run_gathering", lambda _, classifier: GraphOutput(extracted={"action": "investigate", "facts": []}, gaps=[], decision="PROCEED_TO_NEXT_WORKFLOW", **classifier({"action": "investigate", "facts": []})))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="Calls", reason="Find relevant policy"))
    def model(_history, _extraction, evidence, _candidates):
        policy_evidence = next(item for item in evidence if item["kind"] == "approved_knowledge")
        category = "operational" if "intentionally restricted" in policy_evidence["content"] else "bug"
        return ClassificationHypothesis(category=category, explanation="Based on available policy", supporting_evidence=[policy_evidence["id"]], missing_evidence=[], recommended_action="Review evidence", possible_duplicate_ids=[])
    monkeypatch.setattr("app.classification.propose", model)
    endpoint = f"/conversations/{request['id']}/workflow-runs"
    first = client.post(endpoint, headers=requester).json()["outcome"]
    assert first["classification"]["category"] == "operational"
    assert first["classification"]["route_status"] == "evidence_reviewed"
    assert any(e["type"] == "operational.evidence_reviewed" for e in client.get(f"/issues/{request['issue_id']}/ownership", headers=requester).json()["events"])
    assert first["tool_execution"]["status"] == "completed"
    assert client.post(f"/knowledge/documents/{policy}/versions", headers=reviewer, json={"expected_version": 1, "content": "Calls after 7 PM are permitted.", "source_reference": "policy:calling", "reason": "Updated policy"}).status_code == 201
    assert client.post(f"/knowledge/documents/{policy}/status", headers=requester, json={"expected_version": 2, "status": "approved", "reason": "Reviewed"}).status_code == 200
    second = client.post(endpoint, headers=requester).json()["outcome"]
    assert second["classification"]["category"] == "bug"
    runs = client.get(f"/issues/{request['issue_id']}/workflow-runs", headers=requester).json()
    assert len(runs) == 2 and {r["outcome"]["classification"]["category"] for r in runs} == {"bug", "operational"}


def test_tool_failure_is_recorded_and_does_not_fabricate_evidence(client, monkeypatch):
    from app.classification import ClassificationHypothesis, SearchPlan
    from app.orchestrator import GraphOutput
    requester = token(client, "org1", "a@example.com")
    request = client.post("/conversations", headers=requester, json={"content": "The service is slow"}).json()
    monkeypatch.setattr("app.orchestrator.run_gathering", lambda _, classifier: GraphOutput(extracted={"action": "investigate", "facts": []}, gaps=[], decision="PROCEED_TO_NEXT_WORKFLOW", **classifier({"action": "investigate", "facts": []})))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="service", reason="Find evidence"))
    def fail_tool(*_args, **_kwargs):
        raise RuntimeError("private failure detail")
    monkeypatch.setattr("app.classification_service.execute", fail_tool)
    monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="bug", explanation="User reports slowness", supporting_evidence=[evidence[0]["id"]], missing_evidence=["Independent evidence"], recommended_action="Investigate", possible_duplicate_ids=[]))
    outcome = client.post(f"/conversations/{request['id']}/workflow-runs", headers=requester).json()["outcome"]
    assert outcome["tool_execution"]["status"] == "failed" and outcome["tool_execution"]["result"] is None
    assert outcome["classification"]["status"] == "provisional"
    assert "private failure detail" not in str(outcome)


def test_real_graph_to_classification_with_controlled_model_responses(client, monkeypatch):
    from app.classification import ClassificationHypothesis, SearchPlan
    from app.llm import ExtractedFact, Extraction
    requester = token(client, "org1", "a@example.com")
    request = client.post("/conversations", headers=requester, json={"content": "Reports dashboard displays empty values."}).json()
    monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="investigate", facts=[ExtractedFact(key="objective", value="Restore dashboard", kind="claim"), ExtractedFact(key="affected_component", value="Reports dashboard", kind="claim"), ExtractedFact(key="observed_behavior", value="Empty values", kind="claim")], unknown=[]))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="dashboard", reason="Find history"))
    monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="bug", explanation="Reported unexpected dashboard behaviour", supporting_evidence=[evidence[0]["id"]], missing_evidence=["Reproduction"], recommended_action="Investigate", possible_duplicate_ids=[]))
    result = client.post(f"/conversations/{request['id']}/workflow-runs", headers=requester).json()
    assert result["status"] == "completed"
    assert result["outcome"]["decision"] == "PROCEED_TO_NEXT_WORKFLOW"
    assert result["outcome"]["classification"]["category"] == "bug"
    assert result["outcome"]["tool_execution"]["status"] == "completed"
    classification = result["outcome"]["classification"]
    assert classification["route_status"] == "blocked_target"
    investigation = client.get(f"/investigations/{classification['investigation_id']}", headers=requester).json()
    assert investigation["status"] == "blocked_target"
    assert investigation["events"][0]["details"]["context"]["issue_id"] == request["issue_id"]


def test_auto_diagnostics_requires_explicit_org_and_deduplicates(client, monkeypatch):
    from app.config import settings
    from app.classification import ClassificationHypothesis, SearchPlan
    from app.llm import ExtractedFact, Extraction
    requester = token(client, "org1", "a@example.com")
    request = client.post("/conversations", headers=requester, json={"content": "Dashboard is empty"}).json()
    monkeypatch.setattr(settings, "auto_investigation_target", "collection_fixture")
    monkeypatch.setattr(settings, "auto_investigation_org_ids", "org1")
    monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="investigate", facts=[ExtractedFact(key="objective", value="Fix", kind="claim"), ExtractedFact(key="affected_component", value="Dashboard", kind="claim"), ExtractedFact(key="observed_behavior", value="Empty", kind="claim")], unknown=[]))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="dashboard", reason="Find history"))
    monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="bug", explanation="Reported error", supporting_evidence=[evidence[0]["id"]], missing_evidence=[], recommended_action="Investigate", possible_duplicate_ids=[]))
    from app.models import InvestigationJob
    endpoint = f"/conversations/{request['id']}/workflow-runs"
    first = client.post(endpoint, headers=requester).json()["outcome"]["classification"]
    second = client.post(endpoint, headers=requester).json()["outcome"]["classification"]
    assert first["route_status"] == "investigation_created" and second["route_status"] == "existing_investigation"
    session = next(app.dependency_overrides[get_db]())
    try:
        jobs = session.query(InvestigationJob).filter_by(investigation_id=first["investigation_id"]).all()
        assert len(jobs) == 1 and jobs[0].status == "pending"
    finally:
        session.close()
    assert second["investigation_id"] == first["investigation_id"]
    other = token(client, "org2", "b@example.com")
    other_request = client.post("/conversations", headers=other, json={"content": "Dashboard is empty"}).json()
    blocked = client.post(f"/conversations/{other_request['id']}/workflow-runs", headers=other).json()["outcome"]["classification"]
    assert blocked["route_status"] == "blocked_target"


def test_non_bug_classification_does_not_start_bug_investigation(client, monkeypatch):
    from app.classification import ClassificationHypothesis, SearchPlan
    from app.llm import ExtractedFact, Extraction
    requester = token(client, "org1", "a@example.com")
    request = client.post("/conversations", headers=requester, json={"content": "Add exports for managers"}).json()
    monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="clarify_product_request", facts=[ExtractedFact(key="objective", value="Export reports", kind="claim"), ExtractedFact(key="affected_users", value="Managers", kind="claim"), ExtractedFact(key="desired_outcome", value="Download reports", kind="claim")], unknown=[]))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="export", reason="Find existing capability"))
    monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="new_feature", explanation="Requested new capability", supporting_evidence=[evidence[0]["id"]], missing_evidence=[], recommended_action="Product review", possible_duplicate_ids=[]))
    result = client.post(f"/conversations/{request['id']}/workflow-runs", headers=requester).json()
    assert result["outcome"]["classification"]["route_status"] == "blocked_no_product_manager"
    assert client.get(f"/issues/{request['issue_id']}/investigations", headers=requester).json() == []


def test_product_manager_routes_to_one_reviewable_draft(client, monkeypatch):
    from app.classification import ClassificationHypothesis, SearchPlan
    from app.llm import ExtractedFact, Extraction
    manager = token(client, "org1", "a@example.com")
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u1").role = "product_manager"; session.commit()
    finally:
        session.close()
    request = client.post("/conversations", headers=manager, json={"content": "Add exports for managers"}).json()
    monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="clarify_product_request", facts=[ExtractedFact(key="objective", value="Export reports", kind="claim"), ExtractedFact(key="affected_users", value="Managers", kind="claim"), ExtractedFact(key="desired_outcome", value="Download reports", kind="claim")], unknown=[]))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="export", reason="Check knowledge"))
    monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="enhancement", explanation="Requested improvement", supporting_evidence=[evidence[0]["id"]], missing_evidence=[], recommended_action="Product review", possible_duplicate_ids=[]))
    endpoint = f"/conversations/{request['id']}/workflow-runs"
    first = client.post(endpoint, headers=manager).json()["outcome"]["classification"]
    second = client.post(endpoint, headers=manager).json()["outcome"]["classification"]
    assert first["route_status"] == "draft_created" and second["route_status"] == "existing_draft"
    assert first["document_id"] == second["document_id"]
    draft = client.get(f"/product-documents/{first['document_id']}", headers=manager).json()
    assert draft["status"] == "draft" and "business_problem" in draft["review_gaps"]


def test_fixture_reproduction_enforces_permissions_and_records_failure(client, monkeypatch):
    from app.sandbox_runner import SandboxResult
    requester = token(client, "org1", "a@example.com")
    engineer = token(client, "org1", "reviewer@example.com")
    outsider = token(client, "org2", "b@example.com")
    issue = client.post("/conversations", headers=requester, json={"content": "Collection mismatch"}).json()["issue_id"]
    investigation = client.post(f"/issues/{issue}/investigations", headers=engineer).json()["id"]
    endpoint = f"/investigations/{investigation}/fixture-reproduction"
    assert client.post(endpoint, headers=requester).status_code == 403
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u2").role = "engineer"
        session.commit()
    finally:
        session.close()
    assert client.post(endpoint, headers=outsider).status_code == 404
    monkeypatch.setattr("app.investigation_api.run_fixture", lambda: SandboxResult(1, "assertion failed", False))
    response = client.post(endpoint, headers=engineer)
    assert response.json()["status"] == "fixture_test_failed"
    assert client.post(endpoint, headers=engineer).status_code == 409
    events = client.get(f"/investigations/{investigation}", headers=engineer).json()["events"]
    assert any(e["type"] == "fixture.completed" and e["details"]["output"] == "assertion failed" for e in events)


def test_fixture_unavailable_is_not_marked_reproduced(client, monkeypatch):
    from app.sandbox_runner import SandboxResult
    engineer = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=engineer, json={"content": "Bug"}).json()["issue_id"]
    investigation = client.post(f"/issues/{issue}/investigations", headers=engineer).json()["id"]
    monkeypatch.setattr("app.investigation_api.run_fixture", lambda: SandboxResult(None, "Docker unavailable", False))
    response = client.post(f"/investigations/{investigation}/fixture-reproduction", headers=engineer)
    assert response.json()["status"] == "sandbox_unavailable"


def test_fixture_analysis_without_llm_preserves_investigation_state(client, monkeypatch):
    from app.config import settings
    engineer = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=engineer, json={"content": "Bug"}).json()["issue_id"]
    investigation = client.post(f"/issues/{issue}/investigations", headers=engineer).json()["id"]
    monkeypatch.setattr(settings, "llm_api_key", "")
    response = client.post(f"/investigations/{investigation}/analyse-fixture", headers=engineer)
    assert response.status_code == 409 and response.json()["detail"] == "LLM_NOT_CONFIGURED"
    assert client.get(f"/investigations/{investigation}", headers=engineer).json()["status"] == "awaiting_investigation"


def test_fixture_repair_requires_evidence_and_records_review_only_result(client, monkeypatch):
    from app.config import settings
    from app.sandbox_runner import SandboxResult
    engineer = token(client, "org1", "reviewer@example.com")
    requester = token(client, "org1", "a@example.com")
    issue = client.post("/conversations", headers=requester, json={"content": "Incorrect total"}).json()["issue_id"]
    investigation = client.post(f"/issues/{issue}/investigations", headers=engineer).json()["id"]
    endpoint = f"/investigations/{investigation}/repair-fixture"
    assert client.post(endpoint, headers=requester, json={"reason": "Approve"}).status_code == 403
    assert client.post(endpoint, headers=engineer, json={"reason": "Approve"}).status_code == 409
    monkeypatch.setattr(settings, "llm_api_key", "controlled-test-key")
    monkeypatch.setattr(settings, "sandbox_worker_url", "http://test-worker")
    monkeypatch.setattr(settings, "sandbox_worker_token", "a" * 32)
    def analysis(_context, record):
        record("tool.completed", {"id": "source", "action": "READ_FILE", "target": "app.py", "exit_code": 0, "output": "source"})
        record("tool.completed", {"id": "test", "action": "RUN_TESTS", "target": "", "exit_code": 1, "output": "failed"})
        hypothesis = {"explanation": "Potential cause", "supporting_evidence_ids": ["source", "test"], "contradictions": [], "unresolved_questions": [], "status": "unverified"}
        record("hypothesis.proposed", hypothesis)
        return {"status": "hypothesis_proposed", "hypothesis": hypothesis}
    monkeypatch.setattr("app.investigation_api.investigation_agent.investigate", analysis)
    assert client.post(f"/investigations/{investigation}/analyse-fixture", headers=engineer).json()["status"] == "hypothesis_proposed"
    monkeypatch.setattr("app.investigation_api.run_fixture", lambda *args, **kwargs: SandboxResult(0, "source", False))
    def controlled_repair(source, evidence, record, runner):
        record("patch.tested", {"number": 1, "exit_code": 1, "output": "failed"})
        record("patch.tested", {"number": 2, "exit_code": 0, "output": "passed"})
        return {"status": "fixture_passed", "sha256": "a" * 64, "diff": "example"}
    monkeypatch.setattr("app.investigation_api.patch_recovery.repair", controlled_repair)
    result = client.post(endpoint, headers=engineer, json={"reason": "Reviewed evidence"}).json()
    assert result["status"] == "fixture_passed_review"
    assert result["publication"] == "blocked_pending_independent_validation"
    assert client.post(endpoint, headers=engineer, json={"reason": "Again"}).status_code == 409
    events = client.get(f"/investigations/{investigation}", headers=engineer).json()["events"]
    assert len([event for event in events if event["type"] == "patch.tested"]) == 2


def test_interrupted_repair_escalates_without_replaying(client):
    from datetime import timedelta
    from app.models import Investigation, InvestigationEvent, now
    engineer = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=engineer, json={"content": "Bug"}).json()["issue_id"]
    investigation = client.post(f"/issues/{issue}/investigations", headers=engineer).json()["id"]
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(Investigation, investigation).status = "repair_running"
        event = InvestigationEvent(investigation_id=investigation, event_type="repair.authorised", details={}, created_at=now())
        session.add(event)
        session.commit()
        endpoint = f"/investigations/{investigation}/recover-interrupted"
        assert client.post(endpoint, headers=engineer).status_code == 409
        event.created_at = now() - timedelta(minutes=31)
        session.commit()
        assert client.post(endpoint, headers=engineer).json()["status"] == "escalated"
        assert client.post(endpoint, headers=engineer).status_code == 409
    finally:
        session.close()


def test_publication_requires_independent_review_and_persists_result(client, monkeypatch):
    import difflib
    import hashlib
    from app.config import settings
    from app.models import Investigation, InvestigationEvent
    engineer = token(client, "org1", "reviewer@example.com")
    reviewer = token(client, "org1", "a@example.com")
    issue = client.post("/conversations", headers=reviewer, json={"content": "Incorrect total"}).json()["issue_id"]
    investigation = client.post(f"/issues/{issue}/investigations", headers=engineer).json()["id"]
    source, candidate = "old\n", "new\n"
    diff = "".join(difflib.unified_diff(source.splitlines(keepends=True), candidate.splitlines(keepends=True), fromfile="a/app.py", tofile="b/app.py"))
    digest = hashlib.sha256(diff.encode()).hexdigest()
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u1").role = "admin"
        session.get(Investigation, investigation).status = "fixture_passed_review"
        for kind, details in [("tool.completed", {"id": "source", "action": "READ_FILE", "target": "app.py", "exit_code": 0, "output": source}), ("hypothesis.proposed", {"supporting_evidence_ids": ["source"]}), ("repair.authorised", {"actor_id": "u3"}), ("reproduction", {"exit_code": 1, "timed_out": False, "output": "failed"}), ("patch.proposed", {"sha256": digest, "diff": diff, "number": 1, "reasoning": "Hypothesis"}), ("patch.tested", {"sha256": digest, "number": 1, "exit_code": 0, "timed_out": False, "output": "passed"}), ("repair.completed", {"status": "fixture_passed", "sha256": digest, "diff": diff})]:
            session.add(InvestigationEvent(investigation_id=investigation, event_type=kind, details=details))
            session.flush()
        session.commit()
    finally:
        session.close()
    monkeypatch.setattr(settings, "github_allowed_repository", "example/fixture")
    monkeypatch.setattr(settings, "github_base_branch", "main")
    monkeypatch.setattr(settings, "github_token", "")
    base = f"/investigations/{investigation}/publications"
    publication = client.post(base, headers=engineer).json()["id"]
    assert client.post(base, headers=engineer).json()["id"] == publication
    approve = f"{base}/{publication}/approve"
    assert client.post(approve, headers=engineer, json={"independently_verified": True, "note": "Independent review complete"}).status_code == 403
    assert client.post(approve, headers=reviewer, json={"independently_verified": False, "note": "Independent review complete"}).status_code == 422
    assert client.post(approve, headers=reviewer, json={"independently_verified": True, "note": "Independent review complete"}).status_code == 200
    endpoint = f"{base}/{publication}/publish"
    assert client.post(endpoint, headers=engineer).json()["error"] == "GITHUB_TOKEN_NOT_CONFIGURED"
    monkeypatch.setattr(settings, "github_allowed_repository", "other/repo")
    assert client.post(endpoint, headers=engineer).status_code == 403
    monkeypatch.setattr(settings, "github_allowed_repository", "example/fixture")
    monkeypatch.setattr(settings, "github_token", "fake-test-token")
    from app.github_service import GitHubError
    class FailingClient:
        def __init__(self, *_): pass
        def ref(self, _): raise GitHubError("GitHub API returned HTTP 403")
        def close(self): pass
    monkeypatch.setattr("app.publication_api.GitHubClient", FailingClient)
    assert client.post(endpoint, headers=engineer).json()["status"] == "failed"
    assert client.get(base, headers=engineer).json()[0]["error"] == "GitHub API returned HTTP 403"
    class Client:
        def __init__(self, *_): pass
        def ref(self, _): return "a" * 40
        def publish(self, **kwargs):
            assert kwargs["source"] == source and kwargs["candidate"] == candidate
            return {"commit_sha": "b" * 40, "pr_number": 9, "pr_url": "https://github.com/example/fixture/pull/9", "pr_state": "open", "pr_merged": False}
        def close(self): pass
    monkeypatch.setattr("app.publication_api.GitHubClient", Client)
    assert client.post(endpoint, headers=engineer).json()["pr_number"] == 9
    assert client.post(endpoint, headers=engineer).json()["pr_number"] == 9
    assert client.get(base, headers=engineer).json()[0]["status"] == "published"
    assert any(n["issue_id"] == issue and "pull request" in n["message"] for n in client.get("/notifications", headers=reviewer).json())


def test_duplicate_candidate_is_suggested_not_confirmed(client, monkeypatch):
    from app.classification import ClassificationHypothesis, SearchPlan
    from app.orchestrator import GraphOutput
    requester = token(client, "org1", "a@example.com")
    earlier = client.post("/conversations", headers=requester, json={"content": "Calls are failing"}).json()
    current = client.post("/conversations", headers=requester, json={"content": "Calls fail for some customers"}).json()
    monkeypatch.setattr("app.orchestrator.run_gathering", lambda _, classifier: GraphOutput(extracted={"action": "investigate", "facts": []}, gaps=[], decision="PROCEED_TO_NEXT_WORKFLOW", **classifier({"action": "investigate", "facts": []})))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="Calls", reason="Find related history"))
    def propose(_history, _extraction, evidence, candidates):
        assert any(c["id"] == earlier["issue_id"] for c in candidates)
        return ClassificationHypothesis(category="bug", explanation="Similar report", supporting_evidence=[evidence[0]["id"]], missing_evidence=["Confirm whether causes match"], recommended_action="Compare reports", possible_duplicate_ids=[earlier["issue_id"]])
    monkeypatch.setattr("app.classification.propose", propose)
    result = client.post(f"/conversations/{current['id']}/workflow-runs", headers=requester).json()["outcome"]["classification"]
    assert result["duplicate_status"] == "possible"
    assert result["possible_duplicate_ids"] == [earlier["issue_id"]]


def test_tool_result_survives_classification_failure(client, monkeypatch):
    from app.classification import SearchPlan
    from app.orchestrator import GraphOutput
    requester = token(client, "org1", "a@example.com")
    request = client.post("/conversations", headers=requester, json={"content": "Dashboard broken"}).json()
    monkeypatch.setattr("app.orchestrator.run_gathering", lambda _, classifier: GraphOutput(extracted={"action": "investigate", "facts": []}, gaps=[], decision="PROCEED_TO_NEXT_WORKFLOW", **classifier({"action": "investigate", "facts": []})))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="dashboard", reason="Find evidence"))
    def fail(*_args):
        raise RuntimeError("provider unavailable")
    monkeypatch.setattr("app.classification.propose", fail)
    run = client.post(f"/conversations/{request['id']}/workflow-runs", headers=requester).json()
    assert run["status"] == "failed"
    assert run["outcome"]["tool_execution"]["status"] == "completed"
    assert run["outcome"]["tool_execution"]["result"] == {"mode": "lexical", "results": []}
