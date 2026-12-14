"""Authenticated and audited execution of the requirement-gathering workflow."""
from fastapi import APIRouter, HTTPException
from sqlalchemy import select
from datetime import timedelta, timezone

from . import orchestrator, classification_service
from .main import DB, CurrentUser
from .models import AuditEvent, Conversation, InAppNotification, Investigation, InvestigationEvent, InvestigationJob, Issue, Message, ProductDocument, ProductEvent, ProductVersion, User, WorkflowRun, now
from .bug_context import BugContext
from .product_schema import PRDContent
from .config import settings

router = APIRouter()


def authorised_conversation(db, user, conversation_id):
    row = db.execute(select(Conversation, Issue).join(Issue, Issue.id == Conversation.issue_id).where(Conversation.id == conversation_id, Conversation.organisation_id == user.organisation_id, Issue.organisation_id == user.organisation_id)).first()
    if row is None or (user.role not in {"engineer", "product_manager", "admin"} and row.Issue.requester_id != user.id):
        raise HTTPException(404, "Conversation not found")
    return row.Conversation, row.Issue


@router.post("/conversations/{conversation_id}/workflow-runs", status_code=201)
def create_run(conversation_id: str, db: DB, user: CurrentUser):
    conversation, issue = authorised_conversation(db, user, conversation_id)
    if issue.status in {"closed", "resolved"}:
        raise HTTPException(409, "Closed issues cannot start requirement gathering")
    messages = db.scalars(select(Message).where(Message.conversation_id == conversation.id).order_by(Message.created_at.desc(), Message.id.desc()).limit(20)).all()
    messages.reverse()
    if not messages:
        raise HTTPException(409, "Conversation has no messages")
    last_message_id = messages[-1].id
    history = [{"role": m.role, "content": m.content[:4000]} for m in messages if m.role in {"user", "assistant"}]
    run = WorkflowRun(organisation_id=user.organisation_id, issue_id=issue.id, conversation_id=conversation.id, requested_by=user.id, status="running", outcome={})
    product_to_generate = None
    db.add(run)
    db.flush()
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="workflow.started", details={"run_id": run.id, "module": "requirement_gathering", "actor_id": user.id}))
    db.commit()
    try:
        sourced_history = [{"id": m.id, "role": m.role, "content": m.content[:4000]} for m in messages if m.role in {"user", "assistant"}]
        def record_tool(tool):
            current = db.scalar(select(WorkflowRun).where(WorkflowRun.id == run.id).with_for_update().execution_options(populate_existing=True))
            if current is None or current.status != "running":
                db.rollback()
                raise RuntimeError("Workflow no longer running")
            run.outcome = {"tool_execution": tool}
            run.updated_at = now()
            db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="tool." + tool["status"], details={"run_id": run.id, "tool": tool["tool"], "duration_ms": tool["duration_ms"], "error_type": tool.get("error_type")}))
            db.commit()
        def classify(extraction):
            return classification_service.classify(db, user, issue, sourced_history, extraction, record_tool=record_tool)
        outcome = orchestrator.run_gathering(history, classifier=classify).model_dump(exclude_none=True)
    except Exception as exc:
        current = db.scalar(select(WorkflowRun).where(WorkflowRun.id == run.id).with_for_update().execution_options(populate_existing=True))
        if current is None or current.status != "running":
            db.rollback()
            raise HTTPException(409, "Workflow was interrupted; result was not applied")
        run.status = "failed"
        run.updated_at = now()
        run.outcome = {**run.outcome, "error": "Workflow failed; retry after checking configuration", "error_type": type(exc).__name__}
        db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="workflow.failed", details={"run_id": run.id, "error_type": type(exc).__name__}))
        db.commit()
        return {"id": run.id, "status": run.status, "outcome": run.outcome}
    # Serialise completion against other completions and reject stale results.
    db.execute(select(Conversation.id).where(Conversation.id == conversation.id).with_for_update()).first()
    current_run = db.scalar(select(WorkflowRun).where(WorkflowRun.id == run.id).with_for_update().execution_options(populate_existing=True))
    if current_run is None or current_run.status != "running":
        db.rollback()
        raise HTTPException(409, "Workflow was interrupted; result was not applied")
    latest = db.scalar(select(Message.id).where(Message.conversation_id == conversation.id).order_by(Message.created_at.desc(), Message.id.desc()).limit(1))
    current_issue = db.scalar(select(Issue).where(Issue.id == issue.id, Issue.organisation_id == user.organisation_id).with_for_update().execution_options(populate_existing=True))
    if latest != last_message_id or current_issue is None or current_issue.status in {"closed", "resolved"}:
        run.status = "stale"
        run.outcome = {**run.outcome, "reason": "Conversation or issue state changed during analysis; review before retrying"}
    else:
        run.status = "completed"
        if outcome.get("classification", {}).get("category") == "bug":
            # Investigation records can be viewed by the requester; keep potentially
            # staff-only retrieved text in the authorised source workflow run.
            classification = outcome["classification"]
            context = BugContext(issue_id=issue.id, workflow_run_id=run.id, conversation_id=conversation.id, classification={"category": classification["category"], "status": classification["status"]}, extracted={}, evidence=[{"id": e["id"], "kind": e["kind"]} for e in outcome.get("evidence", [])])
            investigation = db.scalar(select(Investigation).where(Investigation.organisation_id == issue.organisation_id, Investigation.issue_id == issue.id).order_by(Investigation.created_at.desc()).limit(1))
            if investigation is None:
                orgs = {value.strip() for value in settings.auto_investigation_org_ids.split(",") if value.strip()}
                authorised = settings.auto_investigation_target == "collection_fixture" and issue.organisation_id in orgs
                investigation = Investigation(organisation_id=issue.organisation_id, issue_id=issue.id, origin_run_id=run.id, status="awaiting_investigation" if authorised else "blocked_target")
                db.add(investigation)
                db.flush()
                db.add(InvestigationEvent(investigation_id=investigation.id, event_type="investigation.routed", details={"context": context.model_dump(), "mode": "read_only", "note": "Authorised fixture selected" if authorised else "No authorised diagnostic target configured"}))
                db.add(AuditEvent(organisation_id=issue.organisation_id, issue_id=issue.id, event_type="investigation.routed", details={"run_id": run.id, "investigation_id": investigation.id, "mode": "read_only", "status": investigation.status}))
                if authorised:
                    db.add(InvestigationJob(investigation_id=investigation.id, organisation_id=issue.organisation_id, requested_by=user.id, status="pending"))
                    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="investigation.queued", details={"target": "collection_fixture"}))
                outcome["classification"]["route_status"] = "investigation_created" if authorised else "blocked_target"
            else:
                outcome["classification"]["route_status"] = "existing_investigation"
            outcome["classification"]["investigation_id"] = investigation.id
        elif outcome.get("classification", {}).get("category") in {"new_feature", "enhancement"} and user.role in {"product_manager", "admin"}:
            document = db.scalar(select(ProductDocument).where(ProductDocument.organisation_id == issue.organisation_id, ProductDocument.issue_id == issue.id, ProductDocument.status == "draft").order_by(ProductDocument.created_at.desc()).limit(1))
            created = document is None
            if created:
                document = ProductDocument(organisation_id=issue.organisation_id, issue_id=issue.id)
                db.add(document)
                db.flush()
                db.add(ProductVersion(document_id=document.id, number=1, content=PRDContent(title=issue.title).model_dump(), change_reason="Created from classified issue; details require review", author_id=user.id))
                product_to_generate = document.id
            db.add(ProductEvent(document_id=document.id, version=document.current_version, event_type="workflow.routed", actor_id=user.id, details={"run_id": run.id}))
            db.add(AuditEvent(organisation_id=issue.organisation_id, issue_id=issue.id, event_type="product.routed", details={"run_id": run.id, "document_id": document.id}))
            outcome["classification"]["route_status"] = "draft_created" if created else "existing_draft"
            outcome["classification"]["document_id"] = document.id
        elif outcome.get("classification", {}).get("category") in {"new_feature", "enhancement"}:
            # A requester cannot create a product document on behalf of staff.
            # Route it to authorised reviewers and keep repeated runs idempotent.
            reviewers = db.scalars(select(User).where(User.organisation_id == issue.organisation_id, User.role.in_(["product_manager", "admin"]))).all()
            for reviewer in reviewers:
                key = "product-routing:" + issue.id
                existing = db.scalar(select(InAppNotification.id).where(InAppNotification.recipient_id == reviewer.id, InAppNotification.deduplication_key == key))
                if existing is None:
                    db.add(InAppNotification(organisation_id=issue.organisation_id, issue_id=issue.id, recipient_id=reviewer.id, deduplication_key=key, message="A feature request needs product review."))
            outcome["classification"]["route_status"] = "product_review_requested" if reviewers else "blocked_no_product_manager"
            db.add(AuditEvent(organisation_id=issue.organisation_id, issue_id=issue.id, event_type="product.review_routed", details={"run_id": run.id, "recipient_count": len(reviewers), "status": outcome["classification"]["route_status"]}))
        elif outcome.get("classification", {}).get("category") == "operational":
            # Classification already performed the authorised knowledge lookup. Keep
            # its evidence attached to the issue without asserting a verified cause.
            refs = outcome["classification"].get("supporting_evidence", [])
            db.add(AuditEvent(organisation_id=issue.organisation_id, issue_id=issue.id, event_type="operational.evidence_reviewed", details={"run_id": run.id, "evidence_refs": refs, "status": "provisional"}))
            outcome["classification"]["route_status"] = "evidence_reviewed"
        run.outcome = outcome
        if outcome["decision"] == "ASK_USER":
            db.add(Message(conversation_id=conversation.id, role="assistant", content=outcome["question"]))
        elif outcome["decision"] == "PROCEED_TO_NEXT_WORKFLOW" and outcome.get("classification"):
            classification = outcome["classification"]
            answer = (f"Initial assessment (needs review): {classification['category'].replace('_', ' ')}. "
                      f"{classification['explanation']}\n\nNext step: {classification['recommended_action']}")
            db.add(Message(conversation_id=conversation.id, role="assistant", content=answer))
        elif outcome["decision"] == "REQUEST_HUMAN_REVIEW":
            db.add(Message(conversation_id=conversation.id, role="assistant", content="I need a person to review the missing or conflicting information before continuing."))
    run.updated_at = now()
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="workflow." + run.status, details={"run_id": run.id, "decision": run.outcome.get("decision")}))
    db.commit()
    if product_to_generate:
        from .product_api import GenerateDraftInput, generate_product_draft
        try:
            generated = generate_product_draft(product_to_generate, GenerateDraftInput(expected_version=1), db, user)
            run.outcome = {**run.outcome, "product_generation": {"status": "draft_generated", "document_id": product_to_generate, "version": generated["version"]}}
        except Exception as exc:
            db.rollback()
            reason = str(exc.detail) if isinstance(exc, HTTPException) else "Draft generation failed"
            run.outcome = {**run.outcome, "product_generation": {"status": "blocked", "document_id": product_to_generate, "reason": reason}}
        db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="product.generation_" + run.outcome["product_generation"]["status"], details={"run_id": run.id, "document_id": product_to_generate}))
        db.commit()
    return {"id": run.id, "status": run.status, "outcome": run.outcome}


@router.post("/workflow-runs/{run_id}/recover-interrupted")
def recover_interrupted_run(run_id: str, db: DB, user: CurrentUser):
    if user.role not in {"engineer", "product_manager", "admin"}:
        raise HTTPException(403, "Staff role required")
    run = db.scalar(select(WorkflowRun).where(WorkflowRun.id == run_id, WorkflowRun.organisation_id == user.organisation_id).with_for_update())
    if run is None:
        raise HTTPException(404, "Workflow run not found")
    if run.status != "running":
        raise HTTPException(409, "Workflow is not running")
    timestamp = run.updated_at
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    if timestamp > now() - timedelta(minutes=30):
        raise HTTPException(409, "Workflow may still be running")
    run.status = "escalated"
    run.outcome = {**run.outcome, "reason": "Interrupted workflow requires review; no actions were replayed"}
    run.updated_at = now()
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=run.issue_id, event_type="workflow.interrupted", details={"run_id": run.id, "actor_id": user.id, "outcome": "escalated"}))
    db.commit()
    return {"id": run.id, "status": run.status}


@router.get("/issues/{issue_id}/workflow-runs")
def list_runs(issue_id: str, db: DB, user: CurrentUser):
    issue = db.scalar(select(Issue).where(Issue.id == issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None or (user.role not in {"engineer", "product_manager", "admin"} and issue.requester_id != user.id):
        raise HTTPException(404, "Issue not found")
    query = select(WorkflowRun).where(WorkflowRun.issue_id == issue.id, WorkflowRun.organisation_id == user.organisation_id)
    if user.role not in {"engineer", "product_manager", "admin"}:
        query = query.where(WorkflowRun.requested_by == user.id)
    runs = db.scalars(query.order_by(WorkflowRun.created_at.desc()).limit(50)).all()
    return [{"id": r.id, "status": r.status, "outcome": r.outcome, "created_at": r.created_at} for r in runs]
