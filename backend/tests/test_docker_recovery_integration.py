"""Opt-in real sandbox recovery; model candidates are controlled test inputs."""
import os
from pathlib import Path
import pytest

pytestmark = pytest.mark.skipif(os.getenv("RUN_DOCKER_TESTS") != "1", reason="Requires an explicitly built Docker sandbox")


def test_real_failed_patch_then_successful_candidate():
    from app.patch_recovery import Candidate, repair
    source = (Path(__file__).resolve().parents[2] / "sandbox_collection" / "app.py").read_text()
    fixed = source.replace('payments.c.status == "settled"', 'payments.c.status.in_(("settled", "cleared"))')
    assert fixed != source
    candidates = iter([Candidate(reasoning="Unchanged first candidate", source=source), Candidate(reasoning="Include both received statuses", source=fixed)])
    events = []
    result = repair(source, "Fixture regression describes the reported discrepancy", lambda kind, data: events.append((kind, data)), generator=lambda *_: next(candidates))
    assert result["status"] == "fixture_passed"
    tests = [data for kind, data in events if kind == "patch.tested"]
    assert len(tests) == 2 and tests[0]["exit_code"] == 1 and tests[1]["exit_code"] == 0
    assert "FAILED" in tests[0]["output"] and "1 passed" in tests[1]["output"]
