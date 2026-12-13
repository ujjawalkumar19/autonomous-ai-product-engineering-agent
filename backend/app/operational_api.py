"""Staff-attested comparison of approved policy and configuration records."""
import json
from datetime import time
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from .main import DB, CurrentUser
from .models import AuditEvent, Issue, KnowledgeDocument, KnowledgeVersion, WorkflowRun
from .operational_comparison import RestrictionEvidence, compare_restrictions

router = APIRouter()


@router.get("/issues/{issue_id}/operational-comparisons")
def list_comparisons(issue_id: str, db: DB, user: CurrentUser):
    if user.role not in {"engineer", "product_manager", "admin"}:
        raise HTTPException(403, "Staff role required")
    issue = db.scalar(select(Issue).where(Issue.id == issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None:
        raise HTTPException(404, "Issue not found")
    events = db.scalars(select(AuditEvent).where(AuditEvent.organisation_id == user.organisation_id, AuditEvent.issue_id == issue.id, AuditEvent.event_type == "operational.compared").order_by(AuditEvent.created_at.desc()).limit(50)).all()
    return [{"id": event.id, "created_at": event.created_at, **event.details} for event in events]


class ComparisonInput(BaseModel):
    policy_document_id: str
    configuration_document_id: str
    observed_cutoff: time
    observation_reference: str = Field(min_length=1, max_length=1000)


def cutoff_record(db, org_id, document_id, categories):
    row = db.execute(select(KnowledgeDocument, KnowledgeVersion).join(KnowledgeVersion, (KnowledgeVersion.document_id == KnowledgeDocument.id) & (KnowledgeVersion.number == KnowledgeDocument.current_version)).where(KnowledgeDocument.id == document_id, KnowledgeDocument.organisation_id == org_id, KnowledgeDocument.status == "approved", KnowledgeDocument.category.in_(categories))).first()
    if row is None:
        raise HTTPException(404, "Approved evidence record not found")
    try:
        value = json.loads(row.KnowledgeVersion.content)
        if not isinstance(value, dict) or not isinstance(value.get("cutoff"), str):
            raise ValueError("Missing cutoff")
        parsed = time.fromisoformat(value["cutoff"])
        if parsed.tzinfo is not None:
            raise ValueError("Timezone-aware cutoff not supported")
    except (ValueError, TypeError):
        raise HTTPException(422, "Evidence record must contain a local-time cutoff in JSON")
    return parsed, row.KnowledgeVersion


@router.post("/issues/{issue_id}/operational-comparisons", status_code=201)
def compare(issue_id: str, data: ComparisonInput, db: DB, user: CurrentUser):
    if user.role not in {"engineer", "product_manager", "admin"}:
        raise HTTPException(403, "Staff role required")
    issue = db.scalar(select(Issue).where(Issue.id == issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None:
        raise HTTPException(404, "Issue not found")
    if not data.observation_reference.strip() or data.observed_cutoff.tzinfo is not None:
        raise HTTPException(422, "A reference and local observed time are required")
    policy, policy_version = cutoff_record(db, user.organisation_id, data.policy_document_id, {"policy"})
    config, config_version = cutoff_record(db, user.organisation_id, data.configuration_document_id, {"documentation"})
    try:
        result = compare_restrictions(RestrictionEvidence(policy_cutoff=policy, configuration_cutoff=config, observed_cutoff=data.observed_cutoff))
    except ValidationError:
        raise HTTPException(422, "Invalid time evidence")
    details = {**result.model_dump(), "actor_id": user.id, "policy_document_id": data.policy_document_id, "policy_version": policy_version.number, "policy_cutoff": policy.isoformat(), "configuration_document_id": data.configuration_document_id, "configuration_version": config_version.number, "configuration_cutoff": config.isoformat(), "observed_cutoff": data.observed_cutoff.isoformat(), "observation_reference": data.observation_reference, "evidence_status": "staff_attested_not_independently_verified"}
    comparison = AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="operational.compared", details=details)
    db.add(comparison)
    db.flush()
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.organisation_id == user.organisation_id, WorkflowRun.issue_id == issue.id, WorkflowRun.status == "completed").order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc()).limit(1))
    previous = (run.outcome or {}).get("classification", {}) if run else {}
    category = "bug" if result.outcome == "potential_bug" else "operational"
    proposal = {"category": category, "status": "provisional", "previous_category": previous.get("category"), "workflow_run_id": run.id if run else None, "comparison_id": comparison.id, "reason": result.explanation, "evidence_status": details["evidence_status"], "next_action": "Verify source records and observed behaviour before changing the active workflow"}
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="classification.revision_proposed", details=proposal))
    db.commit()
    return {**details, "classification_revision": proposal}
