"""Typed PRD contract and deterministic review checks."""
from pydantic import BaseModel, Field


class FunctionalRequirement(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=4000)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=30)


class Metric(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    baseline: str | None = None
    target: str | None = None
    method: str | None = None
    period: str | None = None
    owner: str | None = None


class PRDContent(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    executive_summary: str = ""
    business_problem: str = ""
    evidence: list[str] = Field(default_factory=list)
    stakeholders: list[str] = Field(default_factory=list)
    current_workflow: str = ""
    goals: list[str] = Field(default_factory=list)
    proposed_solution: str = ""
    alternatives: list[str] = Field(default_factory=list)
    functional_requirements: list[FunctionalRequirement] = Field(default_factory=list)
    non_functional_requirements: list[str] = Field(default_factory=list)
    user_stories: list[str] = Field(default_factory=list)
    edge_cases: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    assumptions_and_risks: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    metrics: list[Metric] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)


def review_gaps(content: PRDContent) -> list[str]:
    gaps = []
    for field in ("business_problem", "stakeholders", "goals", "proposed_solution", "alternatives", "functional_requirements"):
        if not getattr(content, field):
            gaps.append(field)
    ids = [requirement.id for requirement in content.functional_requirements]
    if len(ids) != len(set(ids)):
        gaps.append("duplicate_requirement_ids")
    for requirement in content.functional_requirements:
        if not any(criterion.strip() for criterion in requirement.acceptance_criteria):
            gaps.append(f"acceptance_criteria:{requirement.id}")
    return gaps
