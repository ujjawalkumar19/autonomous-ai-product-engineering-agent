import os
os.environ.setdefault("JWT_SECRET", "test-secret-key-long-enough-for-hmac")
from app.config import settings
from app.classification import ClassificationHypothesis, SearchPlan
from app.llm import ExtractedFact, Extraction
from app import llm
from types import SimpleNamespace
import pytest
from test_api import client


def test_demo_login_is_opt_in_and_reuses_isolated_identity(client, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", False)
    assert client.post("/auth/demo").status_code == 404
    monkeypatch.setattr(settings, "demo_mode", True)
    first = client.post("/auth/demo")
    second = client.post("/auth/demo")
    assert first.status_code == second.status_code == 200
    headers = {"Authorization": "Bearer " + first.json()["access_token"]}
    conversation = client.post("/conversations", headers=headers, json={"content": "Need help"})
    assert conversation.status_code == 201
    other_headers = {"Authorization": "Bearer " + second.json()["access_token"]}
    assert client.get("/conversations", headers=other_headers).json()[0]["id"] == conversation.json()["id"]


def test_chat_saves_model_classification_as_provisional_reply(client, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    headers = {"Authorization": "Bearer " + client.post("/auth/demo").json()["access_token"]}
    monkeypatch.setattr("app.llm.extract", lambda _: Extraction(action="investigate", facts=[ExtractedFact(key="objective", value="Check totals", kind="claim"), ExtractedFact(key="affected_component", value="Dashboard", kind="claim"), ExtractedFact(key="observed_behavior", value="Wrong total", kind="claim")], unknown=[]))
    monkeypatch.setattr("app.classification.plan_search", lambda *_: SearchPlan(query="dashboard", reason="Find context"))
    monkeypatch.setattr("app.classification.propose", lambda _h, _e, evidence, _c: ClassificationHypothesis(category="bug", explanation="Reported mismatch", supporting_evidence=[evidence[0]["id"]], missing_evidence=[], recommended_action="Review evidence", possible_duplicate_ids=[]))
    conversation = client.post("/conversations", headers=headers, json={"content": "Dashboard total is wrong"}).json()
    run = client.post(f"/conversations/{conversation['id']}/workflow-runs", headers=headers)
    assert run.status_code == 201 and run.json()["status"] == "completed"
    messages = client.get(f"/conversations/{conversation['id']}", headers=headers).json()["messages"]
    assert messages[-1]["role"] == "assistant"
    assert "Initial assessment (needs review)" in messages[-1]["content"]


def test_question_retries_invalid_model_output_and_never_returns_a_statement(monkeypatch):
    responses = iter(["The dashboard is wrong.", "Which dashboard is affected?"])
    calls = []
    def parse(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=llm.Question(question=next(responses))))])
    monkeypatch.setattr(llm, "client", lambda: SimpleNamespace(beta=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(parse=parse)))))
    assert llm.question([{"role": "user", "content": "Help"}], "affected_component") == "Which dashboard is affected?"
    assert len(calls) == 2
    responses = iter(["Not a question.", "Still a statement."])
    with pytest.raises(RuntimeError):
        llm.question([{"role": "user", "content": "Help"}], "objective")
