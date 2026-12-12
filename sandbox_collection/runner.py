"""Fixed sandbox entrypoint: copy fixture, optionally replace app.py, run regression."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

payload = json.load(sys.stdin)
candidate = payload.get("candidate")
action = payload.get("action", "test")
path = payload.get("path", "app.py")
query = payload.get("query", "")
allowed_paths = {"app.py", "seed.py", "tests/test_regression.py"}
if action not in {"test", "read_source", "search_source", "inspect_api", "inspect_database", "inspect_logs"} or path not in allowed_paths or not isinstance(query, str) or len(query) > 200:
    raise SystemExit("Invalid operation")
if candidate is not None and (not isinstance(candidate, str) or len(candidate.encode()) > 100000):
    raise SystemExit("Invalid candidate")
if candidate is not None and action != "test":
    raise SystemExit("Candidate only allowed for tests")
with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
    root = Path(tmp) / "fixture"
    shutil.copytree("/app", root, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc"))
    if candidate is not None:
        (root / "app.py").write_text(candidate, encoding="utf-8")
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(root), "HOME": tmp, "TMPDIR": tmp}
    if action == "read_source":
        print(json.dumps({"exit_code": 0, "output": (root / path).read_text(encoding="utf-8")[:30000], "timed_out": False}))
        raise SystemExit(0)
    if action == "search_source":
        if not query.strip():
            raise SystemExit("Search query required")
        matches = []
        for name in sorted(allowed_paths):
            for number, line in enumerate((root / name).read_text(encoding="utf-8").splitlines(), 1):
                if query.casefold() in line.casefold():
                    matches.append(f"{name}:{number}: {line[:500]}")
        print(json.dumps({"exit_code": 0, "output": "\n".join(matches)[:30000], "timed_out": False}))
        raise SystemExit(0)
    if action in {"inspect_api", "inspect_database", "inspect_logs"}:
        # Seed an isolated SQLite copy of the sample dataset, never a production DB.
        env["COLLECTION_DATABASE_URL"] = "sqlite:///" + str(root / "sample.db")
        seed = subprocess.run([sys.executable, str(root / "seed.py")], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15)
        if seed.returncode:
            print(json.dumps({"exit_code": seed.returncode, "output": seed.stderr[-5000:], "timed_out": False}))
            raise SystemExit(0)
        if action == "inspect_database":
            import sqlite3
            with sqlite3.connect(root / "sample.db") as db:
                data = db.execute("SELECT status, COUNT(*), SUM(amount_paise) FROM payments GROUP BY status ORDER BY status").fetchall()
            output = json.dumps({"source": "isolated_sample_database", "payments_by_status": data})
        else:
            import io
            import logging
            sys.path.insert(0, str(root))
            from app import create_app
            from fastapi.testclient import TestClient
            capture = io.StringIO()
            handler = logging.StreamHandler(capture)
            logger = logging.getLogger("collection")
            logger.setLevel(logging.INFO)
            logger.addHandler(handler)
            try:
                response = TestClient(create_app(env["COLLECTION_DATABASE_URL"])).get("/dashboard/summary")
                output = json.dumps({"status_code": response.status_code, "body": response.json()}) if action == "inspect_api" else capture.getvalue()
            finally:
                logger.removeHandler(handler)
        print(json.dumps({"exit_code": 0, "output": output[:30000], "timed_out": False}))
        raise SystemExit(0)
    try:
        run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=45)
        print(json.dumps({"exit_code": run.returncode, "output": run.stdout[-30000:], "timed_out": False}))
    except subprocess.TimeoutExpired:
        print(json.dumps({"exit_code": None, "output": "Test process timed out", "timed_out": True}))
