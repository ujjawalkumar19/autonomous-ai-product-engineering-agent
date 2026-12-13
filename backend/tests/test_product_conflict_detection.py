from app.product_conflicts import ConflictProposal, ConflictProposals
from test_api import client, token
from app.main import app
from app.database import get_db
from app.models import User


def test_conflict_proposal_contract():
    proposal = ConflictProposals(conflicts=[ConflictProposal(message_a="a", message_b="b", section="Access", explanation="Different permissions")])
    assert proposal.conflicts[0].message_a != proposal.conflicts[0].message_b


def test_detect_conflicts_uses_actual_message_sources_and_deduplicates(client, monkeypatch):
    engineer = token(client, "org1", "reviewer@example.com")
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u3").role = "admin"; session.commit()
    finally:
        session.close()
    created = client.post("/conversations", headers=engineer, json={"content": "All agents may download reports"}).json()
    client.post(f"/conversations/{created['id']}/messages", headers=engineer, json={"content": "Only managers may download reports"})
    messages = client.get(f"/conversations/{created['id']}", headers=engineer).json()["messages"]
    doc = client.post(f"/issues/{created['issue_id']}/product-documents", headers=engineer, json={"title": "Reporting access"}).json()["id"]
    monkeypatch.setattr("app.product_conflicts.detect", lambda _: ConflictProposals(conflicts=[ConflictProposal(message_a=messages[0]["id"], message_b=messages[1]["id"], section="Access", explanation="Different download permissions")]))
    endpoint = f"/product-documents/{doc}/detect-conflicts"
    assert client.post(endpoint, headers=engineer).json()["created"] == 1
    assert client.post(endpoint, headers=engineer).json()["created"] == 0
    saved = client.get(f"/product-documents/{doc}", headers=engineer).json()["conflicts"][0]
    assert saved["statement_a"] == messages[0]["content"] and saved["statement_b"] == messages[1]["content"]
    assert saved["status"] == "unresolved"
