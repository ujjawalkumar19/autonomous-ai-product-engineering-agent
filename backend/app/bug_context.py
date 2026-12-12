"""Typed handoff from classification to a read-only investigation."""
from pydantic import BaseModel, Field


class BugContext(BaseModel):
    issue_id: str
    workflow_run_id: str
    conversation_id: str
    classification: dict
    extracted: dict
    evidence: list[dict] = Field(default_factory=list)
