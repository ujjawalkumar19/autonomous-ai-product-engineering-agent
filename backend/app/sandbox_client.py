"""Authenticated client for the opt-in sandbox gateway; no host fallback."""
import httpx
from .config import settings
from .sandbox_runner import SandboxResult


def run_fixture(candidate: str | None = None, *, action: str = "test", query: str = "", path: str = "app.py") -> SandboxResult:
    if not settings.sandbox_worker_url or len(settings.sandbox_worker_token) < 32:
        return SandboxResult(None, "Sandbox worker is not configured", False)
    try:
        with httpx.Client(timeout=75, trust_env=False, follow_redirects=False) as client:
            response = client.post(settings.sandbox_worker_url.rstrip("/") + "/fixture/test", headers={"X-Worker-Token": settings.sandbox_worker_token}, json={"candidate": candidate, "action": action, "query": query, "path": path})
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload.get("output"), str) or not isinstance(payload.get("timed_out"), bool) or (payload.get("exit_code") is not None and type(payload["exit_code"]) is not int):
                raise ValueError("Invalid worker response")
            return SandboxResult(payload["exit_code"], payload["output"][:30000], payload["timed_out"])
    except (httpx.HTTPError, ValueError, KeyError):
        return SandboxResult(None, "Sandbox worker request failed", False)
