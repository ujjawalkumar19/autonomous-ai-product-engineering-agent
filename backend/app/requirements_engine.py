"""Deterministic prerequisites and decision policy for requirement gathering.

Semantic extraction is deliberately outside this module: callers supply sourced facts.
"""
from dataclasses import dataclass
from enum import Enum
from typing import Any


class Status(str, Enum):
    SATISFIED = "satisfied"
    MISSING = "missing"
    INVALID = "invalid"
    CONFLICT = "conflict"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Fact:
    key: str
    value: Any
    source: str
    kind: str = "claim"
    superseded: bool = False


@dataclass(frozen=True)
class Dependency:
    key: str
    required: bool = True
    priority: int = 0
    applies_when: tuple[str, str] | None = None


@dataclass(frozen=True)
class Gap:
    key: str
    status: Status
    required: bool
    priority: int


# These are prerequisites for starting investigation, not for proving a cause.
DEPENDENCIES = {
    "investigate": (
        Dependency("objective", priority=100),
        Dependency("affected_component", priority=90),
        Dependency("observed_behavior", priority=80),
        Dependency("scope", required=False, priority=40),
        Dependency("metric", required=False, priority=30, applies_when=("issue_type", "mismatch")),
        Dependency("time_range", required=False, priority=20, applies_when=("issue_type", "mismatch")),
    ),
    "clarify_product_request": (
        Dependency("objective", priority=100),
        Dependency("affected_users", priority=60),
        Dependency("desired_outcome", priority=80),
    ),
}


def validate(action: str, facts: list[Fact], unknown: set[str] | None = None) -> list[Gap]:
    """Assess prerequisites from active user claims or verified tool results.

    Inferences never satisfy prerequisites. Multiple distinct active claims conflict;
    explicit corrections should mark the prior claim superseded, preserving history.
    """
    if action not in DEPENDENCIES:
        raise ValueError("Unsupported next action")
    unknown = unknown or set()
    active = [f for f in facts if not f.superseded and f.kind in {"claim", "verified"}]
    result = []
    for dep in DEPENDENCIES[action]:
        if dep.applies_when and not any(f.key == dep.applies_when[0] and f.value == dep.applies_when[1] for f in active):
            continue
        values = [f.value for f in active if f.key == dep.key]
        if not values:
            status = Status.UNKNOWN if dep.key in unknown else Status.MISSING
        elif any(not isinstance(v, str) or not v.strip() for v in values):
            status = Status.INVALID
        elif len({v.strip().casefold() for v in values}) > 1:
            status = Status.CONFLICT
        else:
            status = Status.SATISFIED
        result.append(Gap(dep.key, status, dep.required, dep.priority))
    return result


def decide(gaps: list[Gap], attempted: set[str] | None = None) -> tuple[str, str | None]:
    attempted = attempted or set()
    blocking = sorted((g for g in gaps if g.required and g.status != Status.SATISFIED), key=lambda g: -g.priority)
    if not blocking:
        return "PROCEED_TO_NEXT_WORKFLOW", None
    for gap in blocking:
        if gap.status != Status.UNKNOWN and gap.key not in attempted:
            return "ASK_USER", gap.key
    return "REQUEST_HUMAN_REVIEW", None
