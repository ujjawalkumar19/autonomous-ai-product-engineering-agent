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
        assert result.json()["classification_revision"]["category"] == "operational"
        assert result.json()["classification_revision"]["status"] == "provisional"
        mismatch_revision = session.scalar(select(AuditEvent).where(AuditEvent.issue_id == issue, AuditEvent.event_type == "classification.revision_proposed"))
        assert mismatch_revision.details["comparison_id"]
        assert client.get(path, headers=requester).status_code == 403
        history = client.get(path, headers=engineer)
        assert history.status_code == 200
        assert len(history.json()) == 1 and history.json()[0]["outcome"] == "configuration_mismatch"
        event = session.scalar(select(AuditEvent).where(AuditEvent.issue_id == issue, AuditEvent.event_type == "operational.compared"))
        assert event.details["policy_version"] == 1
        config = session.scalar(select(KnowledgeVersion).where(KnowledgeVersion.document_id == "config"))
        config.content = json.dumps({"cutoff": "19:00"})
        session.commit()
        intentional = client.post(path, headers=engineer, json={**payload, "observed_cutoff": "19:00"}).json()
        assert intentional["outcome"] == "intentional_restriction"
        assert intentional["classification_revision"]["category"] == "operational"
        policy = session.scalar(select(KnowledgeVersion).where(KnowledgeVersion.document_id == "policy"))
        policy.content = config.content = json.dumps({"cutoff": "21:00"})
        session.commit()
        bug = client.post(path, headers=engineer, json={**payload, "observed_cutoff": "19:00"}).json()
        assert bug["outcome"] == "potential_bug"
        assert bug["classification_revision"]["category"] == "bug"
        assert bug["classification_revision"]["status"] == "provisional"
    finally:
        session.close()
