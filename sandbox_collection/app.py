"""Deliberately defective sample application for investigation exercises only."""
import logging
import os

from fastapi import FastAPI
from sqlalchemy import Column, ForeignKey, Integer, MetaData, String, Table, create_engine, func, select

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("collection")
metadata = MetaData()
customers = Table("customers", metadata, Column("id", Integer, primary_key=True), Column("name", String(100), nullable=False))
payments = Table("payments", metadata, Column("id", Integer, primary_key=True), Column("customer_id", ForeignKey("customers.id"), nullable=False), Column("amount_paise", Integer, nullable=False), Column("status", String(20), nullable=False))


def create_app(database_url: str | None = None) -> FastAPI:
    engine = create_engine(database_url or os.environ["COLLECTION_DATABASE_URL"], pool_pre_ping=True)
    app = FastAPI(title="Collection sandbox")
    app.state.engine = engine

    @app.get("/dashboard/summary")
    def summary():
        # Deliberate defect: a valid payment category is excluded.
        query = select(func.coalesce(func.sum(payments.c.amount_paise), 0)).where(payments.c.status == "settled")
        with engine.connect() as conn:
            total = conn.execute(query).scalar_one()
        logger.info("dashboard summary total_paise=%s", total)
        return {"collection_total_paise": total}

    return app


if os.environ.get("COLLECTION_DATABASE_URL"):
    app = create_app()
