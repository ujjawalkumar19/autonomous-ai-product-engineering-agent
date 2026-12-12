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
if candidate is not None and (not isinstance(candidate, str) or len(candidate.encode()) > 100000):
    raise SystemExit("Invalid candidate")
with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
    root = Path(tmp) / "fixture"
    shutil.copytree("/app", root, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc"))
    if candidate is not None:
        (root / "app.py").write_text(candidate, encoding="utf-8")
    env = {"PATH": os.environ["PATH"], "PYTHONPATH": str(root), "HOME": tmp, "TMPDIR": tmp}
    try:
        run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=45)
        print(json.dumps({"exit_code": run.returncode, "output": run.stdout[-30000:], "timed_out": False}))
    except subprocess.TimeoutExpired:
        print(json.dumps({"exit_code": None, "output": "Test process timed out", "timed_out": True}))
