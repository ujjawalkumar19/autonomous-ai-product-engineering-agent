"""Deterministic comparison of sourced daily restriction times.

This does not fetch evidence or assert that supplied sources are authoritative.
"""
from datetime import time
from typing import Literal
from pydantic import BaseModel


class RestrictionEvidence(BaseModel):
    policy_cutoff: time
    configuration_cutoff: time
    observed_cutoff: time


class RestrictionComparison(BaseModel):
    outcome: Literal["intentional_restriction", "configuration_mismatch", "potential_bug"]
    explanation: str


def compare_restrictions(evidence: RestrictionEvidence) -> RestrictionComparison:
    if evidence.policy_cutoff != evidence.configuration_cutoff:
        return RestrictionComparison(outcome="configuration_mismatch", explanation="The configured cutoff differs from the approved policy cutoff; observed behaviour requires separate verification.")
    if evidence.observed_cutoff != evidence.configuration_cutoff:
        return RestrictionComparison(outcome="potential_bug", explanation="The observed cutoff differs from both the matching policy and configuration; investigate before confirming a defect.")
    return RestrictionComparison(outcome="intentional_restriction", explanation="The policy, configuration and observed cutoffs agree; validate the evidence and its applicability before taking action.")
