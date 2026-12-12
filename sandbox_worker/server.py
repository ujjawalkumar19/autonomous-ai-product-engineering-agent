"""Trusted, opt-in gateway to one fixed Docker fixture operation."""
import hmac
import os
from threading import BoundedSemaphore
from dataclasses import asdict
from typing import Literal
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sandbox_runner import run_fixture

app = FastAPI()
slot = BoundedSemaphore(1)


class FixtureRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate: str | None = Field(default=None, max_length=100000)
    action: Literal["test", "read_source", "search_source", "inspect_api", "inspect_database", "inspect_logs"] = "test"
    query: str = Field(default="", max_length=200)
    path: Literal["app.py", "seed.py", "tests/test_regression.py"] = "app.py"


@app.get("/health")
def health():
    return {"status": "ready" if len(os.environ.get("SANDBOX_WORKER_TOKEN", "")) >= 32 else "not_configured"}


@app.post("/fixture/test")
def fixture_test(data: FixtureRequest, x_worker_token: str = Header(default="")):
    secret = os.environ.get("SANDBOX_WORKER_TOKEN", "")
    if len(secret) < 32 or not hmac.compare_digest(x_worker_token, secret):
        raise HTTPException(403, "Invalid worker credentials")
    if data.candidate is not None and data.action != "test":
        raise HTTPException(422, "Candidate is only permitted for test execution")
    if not slot.acquire(blocking=False):
        raise HTTPException(429, "Sandbox worker is busy")
    try:
        return asdict(run_fixture(data.candidate, action=data.action, query=data.query, path=data.path))
    finally:
        slot.release()
