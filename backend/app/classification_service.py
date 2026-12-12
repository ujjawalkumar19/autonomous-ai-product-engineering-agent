"""Gather authorised evidence and validate a model classification proposal."""
from time import monotonic
from sqlalchemy import select
from . import classification
from .models import Issue
from .tool_registry import execute


def classify(db, user, issue, history, extraction, record_tool=None):
    plan = classification.plan_search(history, extraction)
    started = monotonic()
    tool_record = {"tool": "knowledge_search", "input": {"query": plan.query}, "reason": plan.reason}
    try:
        with db.begin_nested():
            result = execute("knowledge_search", {"query": plan.query}, db, user)
        tool_record.update({"status": "completed", "result": result})
    except Exception as exc:
        tool_record.update({"status": "failed", "error_type": type(exc).__name__, "result": None})
        result = {"results": []}
    tool_record["duration_ms"] = round((monotonic() - started) * 1000)
    if record_tool is not None:
        record_tool(tool_record)
    evidence = [{"id": "message:" + item["id"], "kind": "user_claim", "content": item["content"]} for item in history if item["role"] == "user"]
    evidence.extend({"id": "knowledge:" + item["id"], "kind": "approved_knowledge", "content": item["excerpt"], "source_reference": item["source_reference"], "category": item["category"], "version": item["version"]} for item in result["results"])
    query = select(Issue).where(Issue.organisation_id == user.organisation_id, Issue.id != issue.id, Issue.title.icontains(plan.query, autoescape=True))
    if user.role not in {"admin", "engineer", "product_manager"}:
        query = query.where(Issue.requester_id == user.id)
    issues = db.scalars(query.order_by(Issue.created_at.desc()).limit(10)).all()
    candidates = [{"id": candidate.id, "title": candidate.title, "status": candidate.status} for candidate in issues]
    hypothesis = classification.propose(history, extraction, evidence, candidates)
    decision = classification.validate_hypothesis(hypothesis, evidence, candidates)
    return {"classification": decision, "evidence": evidence, "duplicate_candidates": candidates, "tool_execution": tool_record}
