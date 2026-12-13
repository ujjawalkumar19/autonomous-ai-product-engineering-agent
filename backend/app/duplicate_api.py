"""Human verification of existing, scoped duplicate candidates."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from .main import DB, CurrentUser
from .models import AuditEvent, Issue, IssueDuplicate, WorkflowRun

router = APIRouter()


class DuplicateConfirmation(BaseModel):
    original_issue_id: str
    workflow_run_id: str
    evidence: str = Field(min_length=10, max_length=4000)


@router.post("/issues/{issue_id}/duplicates", status_code=201)
def confirm_duplicate(issue_id: str, data: DuplicateConfirmation, db: DB, user: CurrentUser):
    if user.role not in {"engineer", "product_manager", "admin"}:
        raise HTTPException(403, "Staff role required")
    issue = db.scalar(select(Issue).where(Issue.id == issue_id, Issue.organisation_id == user.organisation_id).with_for_update())
    original = db.scalar(select(Issue).where(Issue.id == data.original_issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None or original is None:
        raise HTTPException(404, "Issue not found")
    if issue.id == original.id or not data.evidence.strip() or len(data.evidence.strip()) < 10:
        raise HTTPException(422, "Distinct issues and supporting evidence are required")
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.id == data.workflow_run_id, WorkflowRun.issue_id == issue.id, WorkflowRun.organisation_id == user.organisation_id, WorkflowRun.status == "completed"))
    candidates = run.outcome.get("classification", {}).get("possible_duplicate_ids", []) if run else []
    if original.id not in candidates:
        raise HTTPException(409, "Issue is not a candidate in the selected workflow")
    existing = db.scalar(select(IssueDuplicate).where(IssueDuplicate.issue_id == issue.id, IssueDuplicate.original_issue_id == original.id))
    if existing:
        return {"id": existing.id, "status": "confirmed"}
    link = IssueDuplicate(organisation_id=user.organisation_id, issue_id=issue.id, original_issue_id=original.id, workflow_run_id=run.id, confirmed_by=user.id, evidence=data.evidence)
    db.add(link); db.flush()
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="duplicate.confirmed", details={"link_id": link.id, "original_issue_id": original.id, "workflow_run_id": run.id, "actor_id": user.id}))
    db.commit()
    return {"id": link.id, "status": "confirmed"}


@router.get("/issues/{issue_id}/duplicates")
def list_duplicates(issue_id: str, db: DB, user: CurrentUser):
    issue = db.scalar(select(Issue).where(Issue.id == issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None or (user.role not in {"engineer", "product_manager", "admin"} and issue.requester_id != user.id):
        raise HTTPException(404, "Issue not found")
    links = db.scalars(select(IssueDuplicate).where(IssueDuplicate.issue_id == issue.id, IssueDuplicate.organisation_id == user.organisation_id)).all()
    return [{"id": link.id, "original_issue_id": link.original_issue_id, "workflow_run_id": link.workflow_run_id, "confirmed_by": link.confirmed_by, "evidence": link.evidence, "created_at": link.created_at} for link in links]
