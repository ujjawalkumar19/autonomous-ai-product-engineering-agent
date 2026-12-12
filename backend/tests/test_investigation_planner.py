import pytest
from app.investigation_planner import Proposal, validate_proposal


def test_planner_cannot_authorise_its_own_action():
    proposal = Proposal(action="QUERY_DATABASE", target="payments", reason="Compare totals")
    with pytest.raises(PermissionError):
        validate_proposal(proposal, {"READ_FILE"}, {})


def test_retries_are_bounded():
    proposal = Proposal(action="RUN_TESTS", target="regression", reason="Verify")
    with pytest.raises(ValueError):
        validate_proposal(proposal, {"RUN_TESTS"}, {"RUN_TESTS": 2})
