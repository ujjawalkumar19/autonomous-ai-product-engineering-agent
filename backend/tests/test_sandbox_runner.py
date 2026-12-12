from types import SimpleNamespace
from app.sandbox_runner import run_fixture


def test_sandbox_runner_uses_restricted_fixed_command(monkeypatch):
    captured = {}
    def run(command, **kwargs):
        captured["command"] = command
        return SimpleNamespace(returncode=0, stdout='{"exit_code": 1, "output": "failure", "timed_out": false}', stderr="")
    monkeypatch.setattr("app.sandbox_runner.subprocess.run", run)
    result = run_fixture("candidate")
    assert result.exit_code == 1
    assert "--network=none" in captured["command"]
    assert "--read-only" in captured["command"]
    assert "--cap-drop=ALL" in captured["command"]
    assert "-v" not in captured["command"]


def test_sandbox_failure_is_not_a_test_pass(monkeypatch):
    monkeypatch.setattr("app.sandbox_runner.subprocess.run", lambda *a, **kw: SimpleNamespace(returncode=125, stdout="", stderr="daemon unavailable"))
    result = run_fixture()
    assert result.exit_code is None
    assert "daemon unavailable" in result.output
