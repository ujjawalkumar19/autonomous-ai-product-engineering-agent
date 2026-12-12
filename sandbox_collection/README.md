# Collection investigation fixture

This deliberately defective sample must only be used with an isolated test database. Amounts are stored as integer paise. `seed.py` refuses to seed a database containing tables. The regression test describes the desired behaviour and is expected to fail until the defect is fixed. Change the dataset or the application logic to construct additional variants; no investigation result is prewritten.

Run the regression with `PYTHONPATH=sandbox_collection .venv/bin/pytest sandbox_collection/tests -q` from the repository root. To seed PostgreSQL, set `COLLECTION_DATABASE_URL` to a dedicated empty database and run `python sandbox_collection/seed.py`, then start `uvicorn app:app` with `sandbox_collection` on `PYTHONPATH`.

An experimental fixed-image runner is available in `backend/app/sandbox_runner.py`. Build its image with `docker build -t collection-investigation-fixture:local sandbox_collection`. The opt-in authenticated gateway starts network-disabled, read-only containers without host mounts and executes tests in a temporary copy. The gateway itself has Docker socket access and is effectively host-privileged. Never run untrusted code in this fixture on production infrastructure; additional isolation, artifact integrity checks, and security review are required.
