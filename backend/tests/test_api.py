import os
os.environ.setdefault("JWT_SECRET", "test-secret-key-long-enough-for-hmac")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import get_db
from app.main import app, passwords
from app.models import Base, Organisation, User


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions.begin() as db:
        db.add_all([Organisation(id="org1", name="One"), Organisation(id="org2", name="Two")])
        db.add_all([User(id="u1", organisation_id="org1", email="a@example.com", password_hash=passwords.hash("long-password"), role="requester"), User(id="u2", organisation_id="org2", email="b@example.com", password_hash=passwords.hash("long-password"), role="requester"), User(id="u3", organisation_id="org1", email="reviewer@example.com", password_hash=passwords.hash("long-password"), role="engineer")])
    def override():
        with sessions() as db:
            yield db
    app.dependency_overrides[get_db] = override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    engine.dispose()


def token(client, org, email):
    r = client.post("/auth/login", json={"organisation_id": org, "email": email, "password": "long-password"})
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def test_persistence_and_organisation_isolation(client):
    a = token(client, "org1", "a@example.com")
    b = token(client, "org2", "b@example.com")
    created = client.post("/conversations", headers=a, json={"content": "Dashboard is empty"})
    assert created.status_code == 201
    cid = created.json()["id"]
    assert client.post(f"/conversations/{cid}/messages", headers=a, json={"content": "Since yesterday"}).status_code == 201
    assert len(client.get(f"/conversations/{cid}", headers=a).json()["messages"]) == 2
    assert client.get(f"/conversations/{cid}", headers=b).status_code == 404
    assert client.post(f"/conversations/{cid}/messages", headers=b, json={"content": "unauthorised"}).status_code == 404
    assert client.get("/conversations", headers=b).json() == []


def test_login_and_validation(client):
    assert client.post("/auth/login", json={"organisation_id": "org1", "email": "a@example.com", "password": "wrong"}).status_code == 401
    assert client.get("/conversations").status_code in (401, 403)
    assert client.post("/conversations", headers=token(client, "org1", "a@example.com"), json={"content": ""}).status_code == 422


def test_investigation_role_and_organisation_isolation(client):
    requester = token(client, "org1", "a@example.com")
    other = token(client, "org2", "b@example.com")
    issue_id = client.post("/conversations", headers=requester, json={"content": "Numbers are wrong"}).json()["issue_id"]
    assert client.post(f"/issues/{issue_id}/investigations", headers=requester).status_code == 403
    # Roles are read from the database on each request, not trusted from the token.
    override = app.dependency_overrides[get_db]
    session = next(override())
    try:
        session.get(User, "u1").role = "engineer"
        session.commit()
    finally:
        session.close()
    created = client.post(f"/issues/{issue_id}/investigations", headers=requester)
    assert created.status_code == 201
    investigation_id = created.json()["id"]
    result = client.get(f"/investigations/{investigation_id}", headers=requester)
    assert result.json()["events"][0]["type"] == "created"
    assert client.get(f"/investigations/{investigation_id}", headers=other).status_code == 404


def test_approval_requires_separate_authorised_reviewer_and_is_single_use(client):
    requester = token(client, "org1", "a@example.com")
    reviewer = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=requester, json={"content": "Bug"}).json()["issue_id"]
    investigation = client.post(f"/issues/{issue}/investigations", headers=reviewer).json()["id"]
    response = client.post(f"/investigations/{investigation}/approvals", headers=reviewer, json={"action": "publish_pull_request", "artifact_sha256": "a" * 64})
    approval = response.json()["id"]
    path = f"/investigations/{investigation}/approvals/{approval}/decision"
    assert client.post(path, headers=reviewer, json={"decision": "approved"}).status_code == 409
    assert client.post(path, headers=requester, json={"decision": "approved"}).status_code == 403
    override = app.dependency_overrides[get_db]
    session = next(override())
    try:
        session.get(User, "u1").role = "admin"
        session.commit()
    finally:
        session.close()
    assert client.post(path, headers=requester, json={"decision": "approved", "comment": "Reviewed"}).status_code == 200
    assert client.post(path, headers=requester, json={"decision": "rejected"}).status_code == 409
    assert client.get(f"/investigations/{investigation}", headers=requester).json()["approvals"][0]["status"] == "approved"
