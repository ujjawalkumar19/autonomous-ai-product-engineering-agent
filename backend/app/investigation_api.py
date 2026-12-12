"""Controlled, fixture-only diagnostic execution for an investigation."""
from dataclasses import asdict
from datetime import timedelta, timezone
from time import monotonic
from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from .main import DB, CurrentUser
from .models import AuditEvent, Investigation, InvestigationEvent, Issue, Message, Conversation, now
from .sandbox_client import run_fixture
from .config import settings
from . import investigation_agent, patch_recovery
from pydantic import BaseModel, Field

router = APIRouter()


@router.post("/investigations/{investigation_id}/fixture-reproduction")
def reproduce_fixture(investigation_id: str, db: DB, user: CurrentUser):
    if user.role not in {"engineer", "admin"}:
        raise HTTPException(403, "Engineer or admin role required")
    investigation = db.scalar(select(Investigation).where(Investigation.id == investigation_id, Investigation.organisation_id == user.organisation_id).with_for_update())
    if investigation is None:
        raise HTTPException(404, "Investigation not found")
    if investigation.status not in {"awaiting_investigation", "sandbox_unavailable"}:
        raise HTTPException(409, "Investigation cannot start this fixture run")
    investigation.status = "reproduction_running"
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="fixture.started", details={"actor_id": user.id, "target": "collection_test_fixture"}))
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=investigation.issue_id, event_type="investigation.fixture_started", details={"investigation_id": investigation.id, "actor_id": user.id}))
    db.commit()
    started = monotonic()
    try:
        result = run_fixture()
        details = {**asdict(result), "duration_ms": round((monotonic() - started) * 1000), "target": "collection_test_fixture"}
    except Exception as exc:
        details = {"exit_code": None, "timed_out": False, "output": "Sandbox execution failed", "error_type": type(exc).__name__, "duration_ms": round((monotonic() - started) * 1000), "target": "collection_test_fixture"}
    # A failing test is evidence, not confirmation of the reported bug or root cause.
    investigation.status = "sandbox_unavailable" if details["exit_code"] is None else "fixture_test_failed" if details["exit_code"] != 0 else "fixture_test_passed"
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="fixture.completed", details=details))
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=investigation.issue_id, event_type="investigation.fixture_completed", details={"investigation_id": investigation.id, "status": investigation.status, "exit_code": details["exit_code"]}))
    db.commit()
    return {"status": investigation.status, "result": details}


@router.post("/investigations/{investigation_id}/analyse-fixture")
def analyse_fixture(investigation_id: str, db: DB, user: CurrentUser):
    if user.role not in {"engineer", "admin"}:
        raise HTTPException(403, "Engineer or admin role required")
    return execute_authorised_fixture(investigation_id, db, user)


def execute_authorised_fixture(investigation_id: str, db: DB, user):
    investigation = db.scalar(select(Investigation).where(Investigation.id == investigation_id, Investigation.organisation_id == user.organisation_id).with_for_update())
    if investigation is None:
        raise HTTPException(404, "Investigation not found")
    if investigation.status not in {"awaiting_investigation", "blocked_target", "fixture_test_failed", "sandbox_unavailable", "needs_review"}:
        raise HTTPException(409, "Investigation cannot start analysis in its current state")
    if not settings.llm_api_key:
        raise HTTPException(409, "LLM_NOT_CONFIGURED")
    if not settings.sandbox_worker_url or len(settings.sandbox_worker_token) < 32:
        raise HTTPException(503, "SANDBOX_WORKER_NOT_CONFIGURED")
    issue = db.scalar(select(Issue).where(Issue.id == investigation.issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None or issue.status in {"closed", "resolved"}:
        raise HTTPException(409, "Issue is not open")
    messages = db.scalars(select(Message).join(Conversation, Message.conversation_id == Conversation.id).where(Conversation.issue_id == issue.id, Conversation.organisation_id == user.organisation_id, Message.role == "user").order_by(Message.created_at.desc()).limit(10)).all()
    context = "\n".join(m.content[:2000] for m in reversed(messages))
    investigation.status = "analysis_running"
    start_event = InvestigationEvent(investigation_id=investigation.id, event_type="analysis.started", details={"actor_id": user.id, "target": "collection_test_fixture"})
    db.add(start_event)
    db.commit()
    started_at = start_event.created_at
    def record(kind, details):
        current = db.scalar(select(Investigation).where(Investigation.id == investigation_id).with_for_update().execution_options(populate_existing=True))
        if current is None or current.status != "analysis_running":
            db.rollback()
            raise RuntimeError("Investigation no longer running")
        db.add(InvestigationEvent(investigation_id=investigation.id, event_type=kind, details=details))
        db.commit()
    try:
        result = investigation_agent.investigate(context, record)
    except Exception as exc:
        result = {"status": "needs_review", "reason": "Investigation failed", "error_type": type(exc).__name__}
    investigation = db.scalar(select(Investigation).where(Investigation.id == investigation_id).with_for_update().execution_options(populate_existing=True))
    if investigation is None or investigation.status != "analysis_running":
        db.rollback()
        raise HTTPException(409, "Investigation was interrupted; result was not applied")
    investigation.status = result["status"]
    tool_events = db.scalars(select(InvestigationEvent).where(InvestigationEvent.investigation_id == investigation.id, InvestigationEvent.created_at >= started_at, InvestigationEvent.event_type.in_(["tool.completed", "tool.failed"])).order_by(InvestigationEvent.created_at)).all()
    result = {**result, "issue_id": issue.id, "investigation_id": investigation.id, "tools_executed": [event.details for event in tool_events], "evidence_kind": "observed_fixture_outputs", "hypothesis_kind": "unverified", "missing_evidence": result.get("hypothesis", {}).get("unresolved_questions", []) if isinstance(result.get("hypothesis"), dict) else [result.get("reason", "Further review required")], "next_action": "Engineer review required"}
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="analysis.completed", details=result))
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=investigation.issue_id, event_type="investigation.analysis_completed", details={"investigation_id": investigation.id, "status": result["status"], "actor_id": user.id}))
    db.commit()
    return result


class RepairAuthorisation(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)


@router.post("/investigations/{investigation_id}/recover-interrupted")
def recover_interrupted(investigation_id: str, db: DB, user: CurrentUser):
    """Fail closed on abandoned operations; never replay a repair automatically."""
    if user.role not in {"engineer", "admin"}:
        raise HTTPException(403, "Engineer or admin role required")
    investigation = db.scalar(select(Investigation).where(Investigation.id == investigation_id, Investigation.organisation_id == user.organisation_id).with_for_update())
    if investigation is None:
        raise HTTPException(404, "Investigation not found")
    starts = {"reproduction_running": "fixture.started", "analysis_running": "analysis.started", "repair_running": "repair.authorised"}
    if investigation.status not in starts:
        raise HTTPException(409, "Investigation has no interrupted operation")
    started = db.scalar(select(InvestigationEvent).where(InvestigationEvent.investigation_id == investigation.id, InvestigationEvent.event_type == starts[investigation.status]).order_by(InvestigationEvent.created_at.desc(), InvestigationEvent.id.desc()).limit(1))
    if started is None:
        raise HTTPException(409, "Operation start record is missing; manual review required")
    timestamp = started.created_at
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    if timestamp > now() - timedelta(minutes=30):
        raise HTTPException(409, "Operation may still be running; retry recovery after 30 minutes")
    previous = investigation.status
    investigation.status = "escalated" if previous == "repair_running" else "needs_review"
    details = {"previous_status": previous, "status": investigation.status, "actor_id": user.id, "reason": "Interrupted operation requires human review; no action was replayed"}
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="operation.interrupted", details=details))
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=investigation.issue_id, event_type="investigation.interrupted", details={"investigation_id": investigation.id, **details}))
    db.commit()
    return {"status": investigation.status}


@router.post("/investigations/{investigation_id}/repair-fixture")
def repair_fixture(investigation_id: str, data: RepairAuthorisation, db: DB, user: CurrentUser):
    if user.role not in {"engineer", "admin"}:
        raise HTTPException(403, "Engineer or admin role required")
    investigation = db.scalar(select(Investigation).where(Investigation.id == investigation_id, Investigation.organisation_id == user.organisation_id).with_for_update())
    if investigation is None:
        raise HTTPException(404, "Investigation not found")
    if investigation.status != "hypothesis_proposed":
        raise HTTPException(409, "A cited hypothesis is required")
    if not data.reason.strip():
        raise HTTPException(422, "An engineer's authorisation reason is required")
    if not settings.llm_api_key:
        raise HTTPException(409, "LLM_NOT_CONFIGURED")
    if not settings.sandbox_worker_url or len(settings.sandbox_worker_token) < 32:
        raise HTTPException(503, "SANDBOX_WORKER_NOT_CONFIGURED")
    issue = db.scalar(select(Issue).where(Issue.id == investigation.issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None or issue.status in {"closed", "resolved"}:
        raise HTTPException(409, "Issue is not open")
    events = db.scalars(select(InvestigationEvent).where(InvestigationEvent.investigation_id == investigation.id).order_by(InvestigationEvent.created_at.desc(), InvestigationEvent.id.desc())).all()
    hypothesis = next((event.details for event in events if event.event_type == "hypothesis.proposed"), None)
    if not hypothesis:
        raise HTTPException(409, "Hypothesis evidence is unavailable")
    refs = set(hypothesis.get("supporting_evidence_ids", []))
    cited = [event.details for event in events if event.event_type == "tool.completed" and event.details.get("id") in refs]
    source = next((item for item in cited if item.get("action") == "READ_FILE" and item.get("target") == "app.py" and item.get("exit_code") == 0), None)
    failing = next((item for item in cited if item.get("action") in {"RUN_TESTS", "REPRODUCE_BUG"} and item.get("exit_code") == 1), None)
    if not source or not failing:
        raise HTTPException(409, "A cited fixture source file and failing test are required")
    current = run_fixture(action="read_source", path="app.py")
    if current.exit_code != 0 or current.output != source.get("output"):
        raise HTTPException(409, "Fixture source changed or is unavailable; investigate again")
    investigation.status = "repair_running"
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="repair.authorised", details={"actor_id": user.id, "reason": data.reason, "target": "collection_test_fixture"}))
    db.commit()
    def record(kind, details):
        current = db.scalar(select(Investigation).where(Investigation.id == investigation_id).with_for_update().execution_options(populate_existing=True))
        if current is None or current.status != "repair_running":
            db.rollback()
            raise RuntimeError("Repair no longer running")
        db.add(InvestigationEvent(investigation_id=investigation.id, event_type=kind, details=details))
        db.commit()
    try:
        result = patch_recovery.repair(current.output, str({"hypothesis": hypothesis, "cited_evidence": cited})[:20000], record, runner=run_fixture)
    except Exception as exc:
        result = {"status": "escalated", "reason": "Repair execution failed", "error_type": type(exc).__name__}
    # Passing fixture tests are not an independently verified or publishable patch.
    investigation = db.scalar(select(Investigation).where(Investigation.id == investigation_id).with_for_update().execution_options(populate_existing=True))
    if investigation is None or investigation.status != "repair_running":
        db.rollback()
        raise HTTPException(409, "Repair was interrupted; result was not applied")
    investigation.status = "fixture_passed_review" if result["status"] == "fixture_passed" else "escalated"
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="repair.completed", details={**result, "publication": "blocked_pending_independent_validation"}))
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=investigation.issue_id, event_type="investigation.repair_completed", details={"investigation_id": investigation.id, "status": investigation.status, "actor_id": user.id}))
    db.commit()
    return {"status": investigation.status, "result": result, "publication": "blocked_pending_independent_validation"}
