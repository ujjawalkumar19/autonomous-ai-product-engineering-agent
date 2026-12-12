"""Graph stages use backend-controlled validation; LLM output cannot declare readiness."""
from typing import Any, TypedDict
from langgraph.graph import END, START, StateGraph
from . import llm
from .requirements_engine import Fact, decide, validate


class State(TypedDict, total=False):
    history: list[dict[str, str]]
    extracted: dict[str, Any]
    gaps: list[dict[str, Any]]
    decision: str
    question_key: str | None
    question: str | None


def extract_node(state: State):
    return {"extracted": llm.extract(state["history"]).model_dump()}


def validate_node(state: State):
    extraction = state["extracted"]
    facts = [Fact(f["key"], f["value"], "conversation", f["kind"]) for f in extraction["facts"]]
    gaps = validate(extraction["action"], facts, set(extraction["unknown"]))
    decision, key = decide(gaps)
    return {"gaps": [{"key": g.key, "status": g.status.value, "required": g.required, "priority": g.priority} for g in gaps], "decision": decision, "question_key": key}


def question_node(state: State):
    return {"question": llm.question(state["history"], state["question_key"]) if state.get("question_key") else None}


def build_graph(checkpointer=None):
    graph = StateGraph(State)
    graph.add_node("extract", extract_node)
    graph.add_node("validate", validate_node)
    graph.add_node("question", question_node)
    graph.add_edge(START, "extract")
    graph.add_edge("extract", "validate")
    graph.add_edge("validate", "question")
    graph.add_edge("question", END)
    return graph.compile(checkpointer=checkpointer)
