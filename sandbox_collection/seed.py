"""Initialize the sample database; never run against an existing database."""
import os
from sqlalchemy import create_engine, insert, inspect
from app import customers, metadata, payments

engine = create_engine(os.environ["COLLECTION_DATABASE_URL"])
if inspect(engine).get_table_names():
    raise SystemExit("Refusing to seed a non-empty database")
metadata.create_all(engine)
with engine.begin() as conn:
    conn.execute(insert(customers), [{"id": 1, "name": "Sample customer"}, {"id": 2, "name": "Another customer"}])
    conn.execute(insert(payments), [{"id": 1, "customer_id": 1, "amount_paise": 45000000, "status": "settled"}, {"id": 2, "customer_id": 2, "amount_paise": 5000000, "status": "cleared"}])
