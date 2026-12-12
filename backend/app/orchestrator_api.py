"""Authenticated and audited execution of the requirement-gathering workflow."""
from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from . import orchestrator, classification_service
from .main import DB, CurrentUser
from .models import AuditEvent, Conversation, Investigation, InvestigationEvent, Issue, Message, WorkflowRun, now
from .bug_context import BugContext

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
    db.add(run)
    db.flush()
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="workflow.started", details={"run_id": run.id, "module": "requirement_gathering", "actor_id": user.id}))
    db.commit()
    try:
        sourced_history = [{"id": m.id, "role": m.role, "content": m.content[:4000]} for m in messages if m.role in {"user", "assistant"}]
        def record_tool(tool):
            run.outcome = {"tool_execution": tool}
            run.updated_at = now()
            db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="tool." + tool["status"], details={"run_id": run.id, "tool": tool["tool"], "duration_ms": tool["duration_ms"], "error_type": tool.get("error_type")}))
            db.commit()
        def classify(extraction):
            return classification_service.classify(db, user, issue, sourced_history, extraction, record_tool=record_tool)
        outcome = orchestrator.run_gathering(history, classifier=classify).model_dump(exclude_none=True)
    except Exception as exc:
        run.status = "failed"
        run.updated_at = now()
        run.outcome = {**run.outcome, "error": "Workflow failed; retry after checking configuration", "error_type": type(exc).__name__}
        db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="workflow.failed", details={"run_id": run.id, "error_type": type(exc).__name__}))
        db.commit()
        return {"id": run.id, "status": run.status, "outcome": run.outcome}
    # Serialise completion against other completions and reject stale results.
    db.execute(select(Conversation.id).where(Conversation.id == conversation.id).with_for_update()).first()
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
            investigation = Investigation(organisation_id=issue.organisation_id, issue_id=issue.id, origin_run_id=run.id, status="awaiting_investigation")
            db.add(investigation)
            db.flush()
            db.add(InvestigationEvent(investigation_id=investigation.id, event_type="investigation.routed", details={"context": context.model_dump(), "mode": "read_only", "note": "Execution requires an authorised diagnostic target."}))
            db.add(AuditEvent(organisation_id=issue.organisation_id, issue_id=issue.id, event_type="investigation.routed", details={"run_id": run.id, "investigation_id": investigation.id, "mode": "read_only"}))
            outcome["classification"]["route_status"] = "investigation_created"
            outcome["classification"]["investigation_id"] = investigation.id
        run.outcome = outcome
        if outcome["decision"] == "ASK_USER":
            db.add(Message(conversation_id=conversation.id, role="assistant", content=outcome["question"]))
    run.updated_at = now()
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="workflow." + run.status, details={"run_id": run.id, "decision": run.outcome.get("decision")}))
    db.commit()
    return {"id": run.id, "status": run.status, "outcome": run.outcome}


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
