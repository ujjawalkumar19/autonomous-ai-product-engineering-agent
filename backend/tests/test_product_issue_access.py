import os
os.environ.setdefault("JWT_SECRET", "test-secret-key-long-enough-for-hmac")

from app.database import get_db
from app.main import app, passwords
from app.models import User
from test_api import client, token


def test_product_documents_only_visible_to_requester_and_staff(client):
    owner = token(client, "org1", "a@example.com")
    staff = token(client, "org1", "reviewer@example.com")
    issue = client.post("/conversations", headers=owner, json={"content": "Private product request"}).json()["issue_id"]
    session = next(app.dependency_overrides[get_db]())
    try:
        session.get(User, "u3").role = "product_manager"
        session.add(User(id="other", organisation_id="org1", email="other@example.com", password_hash=passwords.hash("long-password"), role="requester"))
        session.commit()
    finally:
        session.close()
    other = token(client, "org1", "other@example.com")
    conversation = client.get("/conversations", headers=owner).json()[0]["id"]
    assert client.get("/conversations", headers=other).json() == []
    assert client.get(f"/conversations/{conversation}", headers=other).status_code == 404
    assert client.post(f"/conversations/{conversation}/messages", headers=other, json={"content": "not authorised"}).status_code == 404
    assert client.get(f"/conversations/{conversation}", headers=staff).status_code == 200
    created = client.post(f"/issues/{issue}/product-documents", headers=staff, json={"title": "Private draft"})
    assert created.status_code == 201
    doc = created.json()["id"]
    assert client.get(f"/issues/{issue}/product-documents", headers=owner).status_code == 200
    assert client.get(f"/product-documents/{doc}", headers=owner).status_code == 200
    assert client.get(f"/issues/{issue}/product-documents", headers=other).status_code == 404
    assert client.get(f"/product-documents/{doc}", headers=other).status_code == 404
    assert client.get(f"/product-documents/{doc}", headers=staff).status_code == 200
    assert client.get(f"/issues/{issue}/ownership", headers=other).status_code == 404
    assert client.get(f"/issues/{issue}/ownership", headers=owner).status_code == 200
