"""Durable queue for explicitly authorised read-only fixture investigations."""
import logging
import time
from datetime import timedelta
from sqlalchemy import or_, select
from .config import settings
from .database import Session
from .models import AuditEvent, Investigation, InvestigationEvent, InvestigationJob, User, now

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3


def process_one(db, executor=None, *, only_job_id=None):
    query = select(InvestigationJob).where(or_((InvestigationJob.status == "pending") & (InvestigationJob.due_at <= now()), (InvestigationJob.status == "running") & (InvestigationJob.lease_until <= now())))
    if only_job_id is not None:
        query = query.where(InvestigationJob.id == only_job_id)
    job = db.scalar(query.order_by(InvestigationJob.created_at).with_for_update(skip_locked=True).limit(1))
    if job is None:
        return False
    investigation = db.scalar(select(Investigation).where(Investigation.id == job.investigation_id, Investigation.organisation_id == job.organisation_id).with_for_update())
    if investigation is None:
        job.status, job.last_error = "escalated", "Investigation unavailable"
        db.commit()
        return True
    if job.status == "running":
        # The previous action may have executed. Never replay an uncertain action.
        job.status, job.last_error = "escalated", "Worker lease expired; review required"
        if investigation.status in {"analysis_running", "awaiting_investigation"}:
            investigation.status = "needs_review"
        db.add(InvestigationEvent(investigation_id=investigation.id, event_type="job.interrupted", details={"job_id": job.id, "reason": job.last_error}))
        db.add(AuditEvent(organisation_id=job.organisation_id, issue_id=investigation.issue_id, event_type="investigation.job_interrupted", details={"job_id": job.id, "investigation_id": investigation.id}))
        db.commit()
        return True
    allowed = {item.strip() for item in settings.auto_investigation_org_ids.split(",") if item.strip()}
    user = db.scalar(select(User).where(User.id == job.requested_by, User.organisation_id == job.organisation_id))
    if settings.auto_investigation_target != "collection_fixture" or job.organisation_id not in allowed or user is None:
        job.status, job.last_error = "blocked", "Target or organisation is no longer authorised"
        investigation.status = "blocked_target"
        db.add(InvestigationEvent(investigation_id=investigation.id, event_type="job.blocked", details={"job_id": job.id, "reason": job.last_error}))
        db.commit()
        return True
    if investigation.status != "awaiting_investigation":
        job.status, job.last_error = "escalated", "Investigation state changed; review required"
        db.commit()
        return True
    if job.attempts >= MAX_ATTEMPTS:
        job.status, job.last_error = "escalated", "Retry limit reached"
        investigation.status = "needs_review"
        db.add(InvestigationEvent(investigation_id=investigation.id, event_type="job.escalated", details={"job_id": job.id, "reason": job.last_error}))
        db.commit()
        return True
    job.status = "running"
    job.attempts += 1
    job.lease_until = now() + timedelta(minutes=30)
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="job.started", details={"job_id": job.id, "attempt": job.attempts}))
    db.commit()
    if executor is None:
        from .investigation_api import execute_authorised_fixture
        executor = execute_authorised_fixture
    try:
        result = executor(investigation.id, db, user)
        error = None
    except Exception as exc:
        db.rollback()
        result = None
        error = getattr(exc, "detail", type(exc).__name__)
    job = db.scalar(select(InvestigationJob).where(InvestigationJob.id == job.id).with_for_update().execution_options(populate_existing=True))
    investigation = db.scalar(select(Investigation).where(Investigation.id == job.investigation_id).with_for_update().execution_options(populate_existing=True))
    if job.status != "running":
        db.rollback()
        return True
    if error:
        job.status, job.last_error = "blocked", str(error)[:500]
        if investigation.status == "awaiting_investigation":
            investigation.status = "blocked_target"
        elif investigation.status == "analysis_running":
            investigation.status = "needs_review"
    elif result.get("status") == "sandbox_unavailable":
        # Only retry when no earlier tool in this attempt produced a result.
        completed = any(item.get("exit_code") is not None for item in result.get("tools_executed", []))
        if not completed and job.attempts < MAX_ATTEMPTS:
            job.status, job.due_at, job.last_error = "pending", now() + timedelta(seconds=30 * job.attempts), "Sandbox unavailable"
            investigation.status = "awaiting_investigation"
        else:
            job.status, job.last_error = "escalated", "Sandbox unavailable; review required"
            investigation.status = "needs_review"
    elif result.get("status") == "hypothesis_proposed":
        job.status, job.last_error = "completed", None
    else:
        job.status, job.last_error = "escalated", "Investigation requires human review"
    job.lease_until = None
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="job." + job.status, details={"job_id": job.id, "attempt": job.attempts, "reason": job.last_error}))
    db.add(AuditEvent(organisation_id=job.organisation_id, issue_id=investigation.issue_id, event_type="investigation.job_" + job.status, details={"job_id": job.id, "investigation_id": investigation.id, "attempt": job.attempts}))
    db.commit()
    return True


def main():
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            with Session() as db:
                processed = process_one(db)
        except Exception as exc:
            log.error("Investigation worker failed (%s)", type(exc).__name__)
            processed = False
        if not processed:
            time.sleep(5)


if __name__ == "__main__":
    main()
