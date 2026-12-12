"""Expected-behaviour regression: deliberately fails against the seeded defect."""
from fastapi.testclient import TestClient
from sqlalchemy import insert
from app import create_app, customers, metadata, payments


def test_dashboard_includes_all_received_payments(tmp_path):
    app = create_app(f"sqlite:///{tmp_path / 'collection.db'}")
    metadata.create_all(app.state.engine)
    with app.state.engine.begin() as conn:
        conn.execute(insert(customers), [{"id": 1, "name": "Customer"}])
        conn.execute(insert(payments), [{"id": 1, "customer_id": 1, "amount_paise": 45000000, "status": "settled"}, {"id": 2, "customer_id": 1, "amount_paise": 5000000, "status": "cleared"}])
    response = TestClient(app).get("/dashboard/summary")
    assert response.status_code == 200
    assert response.json()["collection_total_paise"] == 50000000
