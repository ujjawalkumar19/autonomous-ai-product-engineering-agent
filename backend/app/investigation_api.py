"""Controlled, fixture-only diagnostic execution for an investigation."""
from dataclasses import asdict
from time import monotonic
from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from .main import DB, CurrentUser
from .models import AuditEvent, Investigation, InvestigationEvent
from .sandbox_runner import run_fixture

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
