"""Opt-in worker test; candidates are controlled while all tests run in Docker."""
import json
import os
import pytest

pytestmark = pytest.mark.skipif(os.getenv("RUN_WORKER_TESTS") != "1", reason="Requires configured sandbox worker and fixture image")


def test_real_worker_diagnostics_and_failed_patch_recovery():
    from app.patch_recovery import Candidate, repair
    from app.sandbox_client import run_fixture
    api = run_fixture(action="inspect_api")
    database = run_fixture(action="inspect_database")
    logs = run_fixture(action="inspect_logs")
    source = run_fixture(action="read_source", path="app.py")
    assert api.exit_code == database.exit_code == logs.exit_code == source.exit_code == 0
    assert json.loads(api.output)["body"]["collection_total_paise"] == 45000000
    assert sum(row[2] for row in json.loads(database.output)["payments_by_status"]) == 50000000
    assert "dashboard summary" in logs.output
    fixed = source.output.replace('payments.c.status == "settled"', 'payments.c.status.in_(("settled", "cleared"))')
    assert fixed != source.output
    candidates = iter([Candidate(reasoning="First candidate", source=source.output), Candidate(reasoning="Revised candidate", source=fixed)])
    events = []
    result = repair(source.output, "Fixture evidence", lambda kind, data: events.append((kind, data)), runner=run_fixture, generator=lambda *_: next(candidates))
    assert result["status"] == "fixture_passed"
    tests = [item for kind, item in events if kind == "patch.tested"]
    assert len(tests) == 2 and tests[0]["exit_code"] == 1 and tests[1]["exit_code"] == 0
