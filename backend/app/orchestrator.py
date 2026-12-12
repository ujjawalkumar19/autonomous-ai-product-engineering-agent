"""Controlled entry to the existing requirement-gathering graph.

Runs are durable business records; this is not yet a durable LangGraph checkpoint.
"""
from typing import Any
from pydantic import BaseModel, Field
from .workflow import build_graph


class GapOutput(BaseModel):
    key: str
    status: str
    required: bool
    priority: int


class GraphOutput(BaseModel):
    extracted: dict[str, Any]
    gaps: list[GapOutput]
    decision: str
    question_key: str | None = None
    question: str | None = Field(default=None, max_length=1000)
    classification: dict[str, Any] | None = None
    evidence: list[dict[str, Any]] | None = None
    duplicate_candidates: list[dict[str, Any]] | None = None
    tool_execution: dict[str, Any] | None = None


def run_gathering(history: list[dict[str, str]], classifier=None) -> GraphOutput:
    if not history or len(history) > 20:
        raise ValueError("Conversation history is empty or too long")
    result = build_graph(classifier=classifier).invoke({"history": history})
    output = GraphOutput.model_validate(result)
    if output.decision not in {"ASK_USER", "PROCEED_TO_NEXT_WORKFLOW", "REQUEST_HUMAN_REVIEW"}:
        raise ValueError("Unsupported workflow decision")
    if output.decision == "ASK_USER" and (not output.question_key or not output.question or not output.question.strip()):
        raise ValueError("Missing follow-up question")
    if output.decision != "ASK_USER" and output.question:
        raise ValueError("Unexpected question")
    return output
