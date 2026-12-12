import base64
import difflib
import httpx
import pytest
from app.github_service import GitHubClient, GitHubError
from app.publication_artifact import apply_fixture_diff
from app.publication_artifact import verified_artifact
from types import SimpleNamespace

BASE, FILE, HEAD = "a" * 40, "b" * 40, "c" * 40


def test_diff_restricts_paths_and_matches_source():
    source, candidate = "first\nold\nlast\n", "first\nnew\nlast\n"
    diff = "".join(difflib.unified_diff(source.splitlines(keepends=True), candidate.splitlines(keepends=True), fromfile="a/app.py", tofile="b/app.py"))
    assert apply_fixture_diff(source, diff) == candidate
    with pytest.raises(ValueError):
        apply_fixture_diff(source, diff.replace("b/app.py", "b/../secrets"))
    with pytest.raises(ValueError):
        apply_fixture_diff("different\n", diff)
    with pytest.raises(ValueError):
        apply_fixture_diff(source, diff + "--- a/.env\n+++ b/.env\n")


def test_github_publish_retries_existing_branch_and_pr_without_duplicates():
    state = {"head": None, "content": "old\n", "pr": None, "writes": []}
    def handler(request):
        path = request.url.path
        if path.endswith("/git/ref/heads/main"):
            return httpx.Response(200, json={"object": {"sha": BASE}})
        if path.endswith("/git/ref/heads/agent/test"):
            return httpx.Response(200, json={"object": {"sha": state["head"]}}) if state["head"] else httpx.Response(404)
        if path.endswith("/contents/app.py") and request.method == "GET":
            content = "old\n" if request.url.params.get("ref") == "main" else state["content"]
            return httpx.Response(200, json={"type": "file", "encoding": "base64", "content": base64.b64encode(content.encode()).decode(), "sha": FILE})
        if path.endswith("/git/refs") and request.method == "POST":
            state["writes"].append("branch"); state["head"] = BASE
            return httpx.Response(201, json={})
        if path.endswith("/contents/app.py") and request.method == "PUT":
            state["writes"].append("commit"); state["head"] = HEAD; state["content"] = "new\n"
            return httpx.Response(200, json={})
        if path.endswith("/git/commits/" + HEAD):
            return httpx.Response(200, json={"message": "marker", "parents": [{"sha": BASE}]})
        if path.endswith("/pulls") and request.method == "GET":
            return httpx.Response(200, json=[state["pr"]] if state["pr"] else [])
        if path.endswith("/pulls") and request.method == "POST":
            state["writes"].append("pr"); state["pr"] = {"number": 7, "html_url": "https://github.com/org/repo/pull/7", "state": "open"}
            return httpx.Response(201, json=state["pr"])
        return httpx.Response(500)
    client = GitHubClient("token", "org/repo", "main", transport=httpx.MockTransport(handler))
    kwargs = dict(branch="agent/test", base_sha=BASE, source="old\n", candidate="new\n", marker="marker", title="Fix", body="Evidence")
    assert client.publish(**kwargs)["pr_number"] == 7
    assert client.publish(**kwargs)["pr_number"] == 7
    assert state["writes"] == ["branch", "commit", "pr"]
    client.close()


def test_github_rejects_unsafe_branch_and_http_failure():
    client = GitHubClient("token", "org/repo", "main", transport=httpx.MockTransport(lambda _: httpx.Response(403)))
    with pytest.raises(GitHubError):
        client.publish(branch="main", base_sha=BASE, source="a", candidate="b", marker="m", title="t", body="b")
    with pytest.raises(GitHubError):
        client.ref("main")
    client.close()


def test_missing_or_failed_tests_cannot_become_publishable():
    events = [SimpleNamespace(event_type="repair.authorised", details={}), SimpleNamespace(event_type="repair.completed", details={"status": "fixture_passed", "diff": "fake", "sha256": "wrong"})]
    with pytest.raises(ValueError):
        verified_artifact(events)


def test_blocks_known_secret_patterns():
    source = "old\n"
    candidate = "token = 'ghp_" + "A" * 30 + "'\n"
    diff = "".join(difflib.unified_diff(source.splitlines(keepends=True), candidate.splitlines(keepends=True), fromfile="a/app.py", tofile="b/app.py"))
    with pytest.raises(ValueError):
        apply_fixture_diff(source, diff)
