import os
os.environ.setdefault("JWT_SECRET", "test-secret-key-long-enough-for-hmac")

import httpx
from app.config import settings
from test_api import client, token


def test_ai_status_reports_configuration_and_model_readiness(client, monkeypatch):
    headers = token(client, "org1", "a@example.com")
    assert client.get("/ai-status").status_code in (401, 403)
    monkeypatch.setattr(settings, "llm_api_key", "")
    assert client.get("/ai-status", headers=headers).json() == {"status": "not_configured"}
    monkeypatch.setattr(settings, "llm_api_key", "test-token")
    monkeypatch.setattr(settings, "llm_model", "local-model")
    original = httpx.Client
    def response(data, status=200):
        return lambda **_: original(transport=httpx.MockTransport(lambda request: httpx.Response(status, json=data)))
    monkeypatch.setattr("app.main.httpx.Client", response({"data": [{"id": "local-model"}]}))
    assert client.get("/ai-status", headers=headers).json() == {"status": "ready"}
    monkeypatch.setattr("app.main.httpx.Client", response({"data": []}))
    assert client.get("/ai-status", headers=headers).json() == {"status": "model_unavailable"}
    monkeypatch.setattr("app.main.httpx.Client", response({}, status=503))
    assert client.get("/ai-status", headers=headers).json() == {"status": "unavailable"}
