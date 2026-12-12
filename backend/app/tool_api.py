"""Explicit tool invocation; models cannot authorise or directly execute tools."""
from time import monotonic
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from .main import DB, CurrentUser
from .models import AuditEvent, Issue
from .tool_registry import TOOLS, execute

router = APIRouter()


class ToolInput(BaseModel):
    arguments: dict


@router.get("/tools")
def list_tools(user: CurrentUser):
    return [{"name": t.name, "purpose": t.purpose, "access": t.access, "timeout_seconds": t.timeout_seconds, "input_schema": t.input_schema.model_json_schema(), "output_schema": t.output_schema.model_json_schema()} for t in TOOLS.values() if user.role in t.roles]


@router.post("/issues/{issue_id}/tools/{tool_name}")
def run_tool(issue_id: str, tool_name: str, data: ToolInput, db: DB, user: CurrentUser):
    issue = db.scalar(select(Issue).where(Issue.id == issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None or (user.role not in {"engineer", "product_manager", "admin"} and issue.requester_id != user.id):
        raise HTTPException(404, "Issue not found")
    if tool_name not in TOOLS:
        raise HTTPException(404, "Tool not found")
    started = monotonic()
    try:
        result = execute(tool_name, data.arguments, db, user)
    except (ValueError, ValidationError, PermissionError) as exc:
        db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="tool.rejected", details={"tool": tool_name, "actor_id": user.id, "error_type": type(exc).__name__}))
        db.commit()
        raise HTTPException(422, "Tool input or permission rejected")
    except Exception as exc:
        db.rollback()
        db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="tool.failed", details={"tool": tool_name, "actor_id": user.id, "error_type": type(exc).__name__}))
        db.commit()
        raise HTTPException(503, "Tool execution failed")
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="tool.completed", details={"tool": tool_name, "actor_id": user.id, "duration_ms": round((monotonic() - started) * 1000), "result_count": len(result["results"])}))
    db.commit()
    return result
