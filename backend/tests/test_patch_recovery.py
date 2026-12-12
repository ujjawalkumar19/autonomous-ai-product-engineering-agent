from app.patch_recovery import Candidate, repair
from app.sandbox_runner import SandboxResult


def test_failed_patch_is_recorded_then_retried():
    events = []
    results = iter([SandboxResult(1, "baseline fails", False), SandboxResult(1, "first fails", False), SandboxResult(0, "passed", False)])
    candidates = iter([Candidate(reasoning="first hypothesis", source="first\n"), Candidate(reasoning="revised hypothesis", source="second\n")])
    outcome = repair("original\n", "evidence", lambda kind, data: events.append((kind, data)), runner=lambda _: next(results), generator=lambda *args: next(candidates))
    assert outcome["status"] == "fixture_passed"
    assert [kind for kind, _ in events] == ["reproduction", "patch.proposed", "patch.tested", "patch.proposed", "patch.tested", "validation.fixture_passed"]
    assert events[2][1]["exit_code"] == 1
    assert events[4][1]["exit_code"] == 0


def test_unavailable_sandbox_escalates_without_generating():
    events = []
    outcome = repair("source", "", lambda kind, data: events.append(kind), runner=lambda _: SandboxResult(None, "unavailable", False), generator=lambda *args: pytest.fail("must not generate"))
    assert outcome["status"] == "escalated"
    assert events == ["reproduction", "escalated"]


import pytest
