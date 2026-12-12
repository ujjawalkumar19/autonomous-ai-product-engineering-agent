"""Run a trusted, prebuilt fixture image with no network or host mounts.

The Docker daemon and image are administrator-controlled infrastructure. Never
allow a caller or model to select the image, container options, or command.
"""
import json
import subprocess
from uuid import uuid4
from dataclasses import dataclass


@dataclass(frozen=True)
class SandboxResult:
    exit_code: int | None
    output: str
    timed_out: bool


def run_fixture(candidate: str | None = None, *, action: str = "test", query: str = "", path: str = "app.py") -> SandboxResult:
    if candidate is not None and len(candidate.encode()) > 100000:
        raise ValueError("Candidate exceeds size limit")
    if action not in {"test", "read_source", "search_source", "inspect_api", "inspect_database", "inspect_logs"} or path not in {"app.py", "seed.py", "tests/test_regression.py"} or len(query) > 200:
        raise ValueError("Unsupported fixture operation")
    if candidate is not None and action != "test":
        raise ValueError("Candidate is only permitted for test execution")
    name = "investigation-" + uuid4().hex
    command = ["docker", "run", "--rm", "--pull=never", "--name", name, "-i", "--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=128", "--memory=512m", "--cpus=1", "--user=65534:65534", "--tmpfs=/tmp:rw,nosuid,nodev,size=128m", "collection-investigation-fixture:local", "python", "/app/runner.py"]
    try:
        result = subprocess.run(command, input=json.dumps({"candidate": candidate, "action": action, "query": query, "path": path}), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60, check=False)
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(["docker", "rm", "--force", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return SandboxResult(None, "Sandbox timed out; container cleanup could not be confirmed: " + name, True)
        return SandboxResult(None, "Sandbox timed out; cleanup requested for " + name, True)
    except OSError as exc:
        return SandboxResult(None, f"Sandbox unavailable: {type(exc).__name__}", False)
    if result.returncode != 0:
        return SandboxResult(None, "Sandbox failed to start or execute: " + result.stderr[-4000:], False)
    try:
        payload = json.loads(result.stdout)
        return SandboxResult(payload["exit_code"], payload["output"], payload["timed_out"])
    except (ValueError, KeyError, TypeError):
        return SandboxResult(None, "Sandbox returned an invalid result", False)
