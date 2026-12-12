"""Narrow, read-only diagnostic adapters for explicitly configured resources.

These helpers do not authorise users. Callers must authorise access before use.
"""
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy import text


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: object
    source: str


def read_file(root: Path, relative: str, max_bytes: int = 100_000) -> ToolResult:
    root = root.resolve(strict=True)
    target = (root / relative).resolve(strict=True)
    if not target.is_relative_to(root) or not target.is_file():
        raise PermissionError("File is outside the approved repository")
    if any(part in {".git", ".env", ".aws", ".ssh"} or part.startswith(".env.") for part in target.relative_to(root).parts):
        raise PermissionError("Protected path")
    if target.stat().st_size > max_bytes:
        raise ValueError("File exceeds size limit")
    return ToolResult(True, target.read_text(encoding="utf-8"), str(target.relative_to(root)))


def inspect_api(base_url: str, path: str) -> ToolResult:
    """Fetch an approved endpoint on a configured origin without following redirects."""
    parsed = urlsplit(path)
    if parsed.scheme or parsed.netloc or not path.startswith("/") or path.startswith("//"):
        raise ValueError("Expected a relative absolute-path URL")
    with httpx.Client(base_url=base_url, timeout=5, follow_redirects=False, trust_env=False) as client:
        response = client.get(path)
    return ToolResult(response.is_success, {"status": response.status_code, "body": response.text[:20000]}, path)


def payment_totals(engine) -> ToolResult:
    """Fixed read-only aggregate; database credentials must also be read-only."""
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT status, COUNT(*) AS count, SUM(amount_paise) AS total_paise FROM payments GROUP BY status ORDER BY status")).mappings().all()
    return ToolResult(True, [dict(row) for row in rows], "payments aggregate")
