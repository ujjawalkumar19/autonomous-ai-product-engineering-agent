import importlib
from pathlib import Path
from fastapi.testclient import TestClient


def test_worker_requires_token_and_accepts_only_fixture_request(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "sandbox_worker"))
    from app import sandbox_runner
    monkeypatch.setitem(__import__("sys").modules, "sandbox_runner", sandbox_runner)
    server = importlib.import_module("server")
    from app.sandbox_runner import SandboxResult
    monkeypatch.setenv("SANDBOX_WORKER_TOKEN", "a" * 32)
    monkeypatch.setattr(server, "run_fixture", lambda candidate, **kwargs: SandboxResult(1, "test failed", False))
    client = TestClient(server.app)
    assert client.get("/health").json() == {"status": "ready"}
    assert client.post("/fixture/test", json={}).status_code == 403
    response = client.post("/fixture/test", headers={"X-Worker-Token": "a" * 32}, json={"candidate": "source"})
    assert response.status_code == 200 and response.json()["exit_code"] == 1
    assert client.post("/fixture/test", headers={"X-Worker-Token": "a" * 32}, json={"command": "id"}).status_code == 422
    assert client.post("/fixture/test", headers={"X-Worker-Token": "a" * 32}, json={"candidate": "x" * 100001}).status_code == 422


def test_worker_client_fails_closed_when_unconfigured(monkeypatch):
    from app.config import settings
    from app.sandbox_client import run_fixture
    monkeypatch.setattr(settings, "sandbox_worker_url", "")
    monkeypatch.setattr(settings, "sandbox_worker_token", "")
    result = run_fixture()
    assert result.exit_code is None and "not configured" in result.output
