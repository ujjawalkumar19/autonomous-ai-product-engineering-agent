"""Narrow GitHub REST client; never merges or writes the base branch."""
import base64
import re
from urllib.parse import quote, urlparse
import httpx

REPOSITORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,150}$")
SHA = re.compile(r"^[0-9a-f]{40}$")


class GitHubError(Exception):
    pass


class GitHubClient:
    def __init__(self, token: str, repository: str, base: str, *, transport=None):
        if not token or not REPOSITORY.fullmatch(repository) or ".." in repository or not BRANCH.fullmatch(base) or ".." in base or "//" in base or base.endswith(("/", ".", ".lock")):
            raise GitHubError("GitHub token, repository or base branch is invalid")
        self.repository, self.base = repository, base
        self.client = httpx.Client(base_url="https://api.github.com", headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}, timeout=15, follow_redirects=False, trust_env=False, transport=transport)

    def close(self):
        self.client.close()

    def request(self, method, path, **kwargs):
        try:
            response = self.client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise GitHubError("GitHub connection failed") from exc
        if not response.is_success:
            raise GitHubError(f"GitHub API returned HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as exc:
            raise GitHubError("GitHub returned an invalid response") from exc

    def ref(self, branch, *, missing_ok=False):
        path = f"/repos/{self.repository}/git/ref/heads/{quote(branch, safe='')}"
        try:
            response = self.client.get(path)
        except httpx.HTTPError as exc:
            raise GitHubError("GitHub connection failed") from exc
        if response.status_code == 404 and missing_ok:
            return None
        if not response.is_success:
            raise GitHubError(f"GitHub API returned HTTP {response.status_code}")
        try:
            sha = response.json()["object"]["sha"]
        except (ValueError, KeyError, TypeError) as exc:
            raise GitHubError("GitHub returned an invalid branch reference") from exc
        if not isinstance(sha, str) or not SHA.fullmatch(sha):
            raise GitHubError("GitHub returned an invalid commit SHA")
        return sha

    def file(self, branch):
        data = self.request("GET", f"/repos/{self.repository}/contents/app.py", params={"ref": branch})
        try:
            if data["type"] != "file" or data["encoding"] != "base64":
                raise ValueError("Not a file")
            content = base64.b64decode(data["content"].replace("\n", ""), validate=True).decode("utf-8")
            sha = data["sha"]
        except (ValueError, KeyError, TypeError) as exc:
            raise GitHubError("GitHub returned invalid file content") from exc
        if not isinstance(sha, str) or not SHA.fullmatch(sha) or len(content.encode()) > 100000:
            raise GitHubError("GitHub returned an invalid file")
        return content, sha

    def publish(self, *, branch, base_sha, source, candidate, marker, title, body):
        if not BRANCH.fullmatch(branch) or not branch.startswith("agent/") or branch == self.base or not SHA.fullmatch(base_sha):
            raise GitHubError("Unsafe branch or base SHA")
        if self.ref(self.base) != base_sha:
            raise GitHubError("Base branch changed; new review is required")
        base_content, file_sha = self.file(self.base)
        if base_content != source:
            raise GitHubError("Repository base file differs from investigated source")
        head = self.ref(branch, missing_ok=True)
        if head is None:
            self.request("POST", f"/repos/{self.repository}/git/refs", json={"ref": "refs/heads/" + branch, "sha": base_sha})
            head = base_sha
        if head == base_sha:
            self.request("PUT", f"/repos/{self.repository}/contents/app.py", json={"message": marker, "content": base64.b64encode(candidate.encode()).decode(), "sha": file_sha, "branch": branch})
            head = self.ref(branch)
        commit = self.request("GET", f"/repos/{self.repository}/git/commits/{head}")
        remote_content, _ = self.file(branch)
        if not isinstance(commit, dict) or not isinstance(commit.get("parents"), list) or any(not isinstance(p, dict) for p in commit["parents"]):
            raise GitHubError("GitHub returned an invalid commit")
        if commit.get("message") != marker or [p.get("sha") for p in commit["parents"]] != [base_sha] or remote_content != candidate:
            raise GitHubError("Existing branch does not match the approved artifact")
        owner = self.repository.split("/")[0]
        pulls = self.request("GET", f"/repos/{self.repository}/pulls", params={"state": "all", "head": owner + ":" + branch, "base": self.base, "per_page": 100})
        if not isinstance(pulls, list) or len(pulls) > 1:
            raise GitHubError("Ambiguous pull request state")
        pr = pulls[0] if pulls else self.request("POST", f"/repos/{self.repository}/pulls", json={"title": title[:200], "head": branch, "base": self.base, "body": body, "draft": True})
        if not isinstance(pr, dict):
            raise GitHubError("GitHub returned an invalid pull request")
        number, url = pr.get("number"), pr.get("html_url")
        expected_path = f"/{self.repository}/pull/{number}"
        parsed = urlparse(url) if isinstance(url, str) else None
        if type(number) is not int or number < 1 or not parsed or parsed.scheme != "https" or parsed.netloc != "github.com" or parsed.path.lower() != expected_path.lower() or parsed.query or parsed.fragment:
            raise GitHubError("GitHub returned an invalid pull request reference")
        if pr.get("state") not in {"open", "closed"}:
            raise GitHubError("GitHub returned an invalid pull request status")
        return {"commit_sha": head, "pr_number": number, "pr_url": url, "pr_state": pr["state"], "pr_merged": pr.get("merged_at") is not None}

    def pull_request(self, number):
        if type(number) is not int or number < 1:
            raise GitHubError("Invalid pull request number")
        return self.request("GET", f"/repos/{self.repository}/pulls/{number}")

    def publish_issue(self, *, marker, title, body):
        """Find a previously created issue or create it; fail closed on ambiguous history."""
        if not re.fullmatch(r"agent-ticket:[a-f0-9-]{36}", marker):
            raise GitHubError("Invalid issue marker")
        tag = "<!-- " + marker + " -->"
        matches = []
        for page in range(1, 11):
            issues = self.request("GET", f"/repos/{self.repository}/issues", params={"state": "all", "per_page": 100, "page": page})
            if not isinstance(issues, list):
                raise GitHubError("GitHub returned invalid issues")
            matches.extend(item for item in issues if isinstance(item, dict) and not item.get("pull_request") and isinstance(item.get("body"), str) and tag in item["body"])
            if len(issues) < 100:
                break
        else:
            raise GitHubError("Issue history exceeds safe retry limit")
        if len(matches) > 1:
            raise GitHubError("Ambiguous GitHub issue state")
        issue = matches[0] if matches else self.request("POST", f"/repos/{self.repository}/issues", json={"title": title, "body": body + "\n\n" + tag})
        number = issue.get("number") if isinstance(issue, dict) else None
        url = issue.get("html_url") if isinstance(issue, dict) else None
        parsed = urlparse(url) if isinstance(url, str) else None
        if type(number) is not int or number < 1 or not parsed or parsed.scheme != "https" or parsed.netloc != "github.com" or parsed.path.lower() != f"/{self.repository}/issues/{number}".lower() or parsed.query or parsed.fragment:
            raise GitHubError("GitHub returned an invalid issue reference")
        return {"number": number, "url": url}
