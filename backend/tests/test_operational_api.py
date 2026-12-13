import json
import os
os.environ.setdefault("JWT_SECRET", "test-secret-key-long-enough-for-hmac")
from sqlalchemy import select

from app.database import get_db
from app.main import app
from app.models import AuditEvent, KnowledgeDocument, KnowledgeVersion
from test_api import client, token


def test_approved_evidence_comparison_is_audited_and_tenant_scoped(client):
    requester = token(client, "org1", "a@example.com")
    engineer = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=requester, json={"content": "Calling cutoff"}).json()["issue_id"]
    session = next(app.dependency_overrides[get_db]())
    try:
        for ident, org, category, cutoff in [("policy", "org1", "policy", "19:00"), ("config", "org1", "documentation", "21:00"), ("foreign", "org2", "policy", "19:00")]:
            session.add(KnowledgeDocument(id=ident, organisation_id=org, title=ident, category=category, visibility="internal", status="approved", current_version=1, created_by="u1" if org == "org1" else "u2"))
            session.add(KnowledgeVersion(document_id=ident, number=1, content=json.dumps({"cutoff": cutoff}), source_reference="test evidence", content_sha256="0" * 64, author_id="u1" if org == "org1" else "u2", reason="test"))
        session.commit()
        payload = {"policy_document_id": "policy", "configuration_document_id": "config", "observed_cutoff": "21:00", "observation_reference": "recorded test"}
        path = f"/issues/{issue}/operational-comparisons"
        assert client.post(path, headers=requester, json=payload).status_code == 403
        assert client.post(path, headers=engineer, json={**payload, "policy_document_id": "foreign"}).status_code == 404
        result = client.post(path, headers=engineer, json=payload)
        assert result.status_code == 201, result.text
        assert result.json()["outcome"] == "configuration_mismatch"
        assert result.json()["evidence_status"] == "staff_attested_not_independently_verified"
        assert client.get(path, headers=requester).status_code == 403
        history = client.get(path, headers=engineer)
        assert history.status_code == 200
        assert len(history.json()) == 1 and history.json()[0]["outcome"] == "configuration_mismatch"
        event = session.scalar(select(AuditEvent).where(AuditEvent.issue_id == issue, AuditEvent.event_type == "operational.compared"))
        assert event.details["policy_version"] == 1
    finally:
        session.close()
