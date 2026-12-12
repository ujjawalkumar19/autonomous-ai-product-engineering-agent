"""Opt-in end-to-end fixture repair with PostgreSQL and the real sandbox worker."""
import os
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.skipif(os.getenv("RUN_POSTGRES_TESTS") != "1" or os.getenv("RUN_WORKER_TESTS") != "1", reason="Requires PostgreSQL and the real sandbox worker")


def test_controlled_model_repair_attempts_persist(monkeypatch):
    from datetime import timedelta
    from app.classification import ClassificationHypothesis, SearchPlan
    from app.config import settings
    from app.database import engine, get_db
    from app.investigation_agent import Hypothesis
    from app.investigation_planner import Proposal
    from app.llm import Extraction, ExtractedFact
    from app.main import app, passwords
    from app.models import Investigation, InvestigationEvent, InvestigationJob, Organisation, User, now
    from app.patch_recovery import Candidate
    from app.investigation_worker import process_one

    assert engine.dialect.name == "postgresql" and settings.sandbox_worker_url
    conn = engine.connect()
    transaction = conn.begin()
    sessions = sessionmaker(bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint")
    org_id, user_id = str(uuid4()), str(uuid4())
    try:
        with sessions.begin() as db:
            db.add(Organisation(id=org_id, name="Worker integration"))
            db.add(User(id=user_id, organisation_id=org_id, email="engineer@example.test", password_hash=passwords.hash("integration-test-password"), role="engineer"))
        def override():
            with sessions() as db:
                yield db
        app.dependency_overrides[get_db] = override
        monkeypatch.setattr(settings, "llm_api_key", "controlled-model-test")
        monkeypatch.setattr(settings, "auto_investigation_target", "collection_fixture")
        monkeypatch.setattr(settings, "auto_investigation_org_ids", org_id)
        monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="investigate", facts=[ExtractedFact(key="objective", value="Correct total", kind="claim"), ExtractedFact(key="affected_component", value="Collection dashboard", kind="claim"), ExtractedFact(key="observed_behavior", value="Wrong total", kind="claim")], unknown=[]))
        monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="collection", reason="Find context"))
        monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="bug", explanation="Reported mismatch", supporting_evidence=[evidence[0]["id"]], missing_evidence=["Reproduction"], recommended_action="Investigate", possible_duplicate_ids=[]))
        plan = iter([Proposal(action="READ_FILE", reason="Inspect source", target="app.py"), Proposal(action="RUN_TESTS", reason="Reproduce", target=""), Proposal(action="CONCLUDE", reason="Review evidence", target="")])
        monkeypatch.setattr("app.investigation_planner.propose", lambda *_: next(plan))
        monkeypatch.setattr("app.investigation_agent.form_hypothesis", lambda _context, evidence: Hypothesis(explanation="Review calculation", supporting_evidence_ids=[e["id"] for e in evidence], contradictions=[], unresolved_questions=[]))
        attempts = []
        def controlled_model(source, _evidence, prior):
            attempts.append(len(prior))
            candidate = source if not prior else source.replace('payments.c.status == "settled"', 'payments.c.status.in_(("settled", "cleared"))')
            assert not prior or candidate != source
            return Candidate(reasoning="Controlled test candidate", source=candidate)
        monkeypatch.setattr("app.patch_recovery.generate_candidate", controlled_model)
        with TestClient(app) as client:
            login = client.post("/auth/login", json={"organisation_id": org_id, "email": "engineer@example.test", "password": "integration-test-password"})
            headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            created = client.post("/conversations", headers=headers, json={"content": "Collection dashboard has incorrect totals"}).json()
            workflow = client.post(f"/conversations/{created['id']}/workflow-runs", headers=headers).json()
            investigation_id = workflow["outcome"]["classification"]["investigation_id"]
            with sessions() as db:
                job = db.scalar(select(InvestigationJob).where(InvestigationJob.investigation_id == investigation_id))
                assert process_one(db, only_job_id=job.id) is True
            analysis = client.get(f"/investigations/{investigation_id}", headers=headers)
            assert analysis.status_code == 200 and analysis.json()["status"] == "hypothesis_proposed"
            repair = client.post(f"/investigations/{investigation_id}/repair-fixture", headers=headers, json={"reason": "Controlled integration test"})
            assert repair.status_code == 200 and repair.json()["status"] == "fixture_passed_review"
            assert client.post(f"/investigations/{investigation_id}/repair-fixture", headers=headers, json={"reason": "Retry"}).status_code == 409
            other = client.post("/issues/" + created["issue_id"] + "/investigations", headers=headers).json()["id"]
            with sessions.begin() as db:
                db.get(Investigation, other).status = "repair_running"
                db.add(InvestigationEvent(investigation_id=other, event_type="repair.authorised", details={"reason": "Interrupted test"}, created_at=now() - timedelta(minutes=31)))
            recovery = client.post(f"/investigations/{other}/recover-interrupted", headers=headers)
            assert recovery.status_code == 200 and recovery.json()["status"] == "escalated"
            assert client.post(f"/investigations/{other}/recover-interrupted", headers=headers).status_code == 409
            assert any(e["type"] == "operation.interrupted" for e in client.get(f"/investigations/{other}", headers=headers).json()["events"])
            abandoned = client.post("/issues/" + created["issue_id"] + "/investigations", headers=headers).json()["id"]
            with sessions.begin() as db:
                db.get(Investigation, abandoned).status = "analysis_running"
                expired = InvestigationJob(investigation_id=abandoned, organisation_id=org_id, requested_by=user_id, status="running", attempts=1, lease_until=now() - timedelta(minutes=1))
                db.add(expired); db.flush(); expired_id = expired.id
            with sessions() as db:
                assert process_one(db, executor=lambda *_: pytest.fail("must not replay"), only_job_id=expired_id)
                assert db.get(InvestigationJob, expired_id).status == "escalated"
                assert db.get(Investigation, abandoned).status == "needs_review"
        # Read with a new session after request transactions have committed their savepoints.
        with sessions() as db:
            events = db.scalars(select(InvestigationEvent).where(InvestigationEvent.investigation_id == investigation_id).order_by(InvestigationEvent.created_at)).all()
            tests = [event.details for event in events if event.event_type == "patch.tested"]
            assert len(tests) == 2 and tests[0]["exit_code"] == 1 and tests[1]["exit_code"] == 0
            assert "FAILED" in tests[0]["output"] and "1 passed" in tests[1]["output"]
            assert len([event for event in events if event.event_type == "patch.proposed"]) == 2
            assert attempts == [0, 1]
    finally:
        app.dependency_overrides.clear()
        transaction.rollback()
        conn.close()
