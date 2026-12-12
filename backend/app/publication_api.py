"""Explicit human-reviewed, fixture-only pull request publication."""
import re
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from .main import DB, CurrentUser
from .config import settings
from .github_service import GitHubClient, GitHubError, REPOSITORY, BRANCH
from .models import AuditEvent, InAppNotification, Investigation, InvestigationEvent, Issue, PullRequestPublication
from .publication_artifact import SECRET, verified_artifact

router = APIRouter()


class ReviewInput(BaseModel):
    independently_verified: bool
    note: str = Field(min_length=10, max_length=4000)


def staff(user):
    if user.role not in {"engineer", "admin"}:
        raise HTTPException(403, "Engineer or admin role required")


def investigation_for(db, user, investigation_id):
    obj = db.scalar(select(Investigation).where(Investigation.id == investigation_id, Investigation.organisation_id == user.organisation_id).with_for_update())
    if obj is None:
        raise HTTPException(404, "Investigation not found")
    return obj


def events_for(db, investigation):
    return db.scalars(select(InvestigationEvent).where(InvestigationEvent.investigation_id == investigation.id).order_by(InvestigationEvent.created_at, InvestigationEvent.id)).all()


def artifact_for(db, investigation):
    if investigation.status != "fixture_passed_review":
        raise HTTPException(409, "Passing fixture repair is required")
    try:
        return verified_artifact(events_for(db, investigation))
    except ValueError as exc:
        raise HTTPException(409, str(exc))


def event(db, investigation, user, kind, details):
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type=kind, details={"actor_id": user.id, **details}))
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=investigation.issue_id, event_type="publication." + kind, details={"actor_id": user.id, "investigation_id": investigation.id, **details}))


def publication_for(db, user, investigation, publication_id):
    result = db.scalar(select(PullRequestPublication).where(PullRequestPublication.id == publication_id, PullRequestPublication.investigation_id == investigation.id, PullRequestPublication.organisation_id == user.organisation_id).with_for_update())
    if result is None:
        raise HTTPException(404, "Publication not found")
    return result


@router.post("/investigations/{investigation_id}/publications", status_code=201)
def request_publication(investigation_id: str, db: DB, user: CurrentUser):
    staff(user)
    investigation = investigation_for(db, user, investigation_id)
    artifact = artifact_for(db, investigation)
    repo, base = settings.github_allowed_repository, settings.github_base_branch
    if not REPOSITORY.fullmatch(repo) or ".." in repo or not BRANCH.fullmatch(base) or ".." in base or "//" in base or base.endswith(("/", ".", ".lock")):
        raise HTTPException(503, "An authorised GitHub repository and base branch must be configured")
    existing = db.scalar(select(PullRequestPublication).where(PullRequestPublication.investigation_id == investigation.id, PullRequestPublication.patch_sha256 == artifact["digest"]))
    if existing:
        return {"id": existing.id, "status": existing.status}
    publication = PullRequestPublication(organisation_id=user.organisation_id, issue_id=investigation.issue_id, investigation_id=investigation.id, patch_sha256=artifact["digest"], attempt_number=artifact["attempt"], repository=repo, base_branch=base, branch="agent/" + investigation.id + "-" + artifact["digest"][:12], requested_by=user.id)
    db.add(publication)
    db.flush()
    event(db, investigation, user, "approval_requested", {"publication_id": publication.id, "patch_sha256": publication.patch_sha256, "repository": repo, "base_branch": base})
    db.commit()
    return {"id": publication.id, "status": publication.status}


@router.post("/investigations/{investigation_id}/publications/{publication_id}/approve")
def approve_publication(investigation_id: str, publication_id: str, data: ReviewInput, db: DB, user: CurrentUser):
    staff(user)
    investigation = investigation_for(db, user, investigation_id)
    publication = publication_for(db, user, investigation, publication_id)
    artifact = artifact_for(db, investigation)
    repair_authorisation = next((e for e in reversed(events_for(db, investigation)) if e.event_type == "repair.authorised"), None)
    if publication.status != "awaiting_approval" or publication.patch_sha256 != artifact["digest"]:
        raise HTTPException(409, "Approval is not pending for this artifact")
    if user.id == publication.requested_by or (repair_authorisation and repair_authorisation.details.get("actor_id") == user.id):
        raise HTTPException(403, "An independent reviewer is required")
    if not data.independently_verified or not data.note.strip():
        raise HTTPException(422, "Independent validation and a review note are required")
    publication.status = "approved"
    publication.approved_by = user.id
    publication.review_note = data.note
    event(db, investigation, user, "approved", {"publication_id": publication.id, "patch_sha256": artifact["digest"], "note": data.note})
    db.commit()
    return {"id": publication.id, "status": publication.status}


@router.get("/investigations/{investigation_id}/publications")
def list_publications(investigation_id: str, db: DB, user: CurrentUser):
    staff(user)
    investigation = investigation_for(db, user, investigation_id)
    rows = db.scalars(select(PullRequestPublication).where(PullRequestPublication.investigation_id == investigation.id).order_by(PullRequestPublication.created_at.desc())).all()
    return [{"id": p.id, "status": p.status, "repository": p.repository, "base_branch": p.base_branch, "branch": p.branch, "patch_sha256": p.patch_sha256, "attempt_number": p.attempt_number, "commit_sha": p.commit_sha, "pr_number": p.pr_number, "pr_url": p.pr_url, "pr_state": p.pr_state, "pr_merged": p.pr_merged, "error": p.error, "approved_by": p.approved_by, "review_note": p.review_note} for p in rows]


@router.post("/investigations/{investigation_id}/publications/{publication_id}/publish")
def publish(investigation_id: str, publication_id: str, db: DB, user: CurrentUser):
    staff(user)
    investigation = investigation_for(db, user, investigation_id)
    publication = publication_for(db, user, investigation, publication_id)
    if publication.status == "published":
        return {"status": publication.status, "pr_url": publication.pr_url, "pr_number": publication.pr_number}
    if publication.status not in {"approved", "blocked", "failed"} or not publication.approved_by:
        raise HTTPException(409, "Independent publication approval is required")
    artifact = artifact_for(db, investigation)
    if artifact["digest"] != publication.patch_sha256 or artifact["attempt"] != publication.attempt_number:
        raise HTTPException(409, "Approved patch no longer matches")
    if publication.repository != settings.github_allowed_repository or publication.base_branch != settings.github_base_branch:
        raise HTTPException(403, "Repository or base branch is no longer authorised")
    issue = db.scalar(select(Issue).where(Issue.id == investigation.issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None or issue.status in {"closed", "resolved"}:
        raise HTTPException(409, "Issue is not open")
    if not settings.github_token:
        publication.status, publication.error = "blocked", "GITHUB_TOKEN_NOT_CONFIGURED"
        event(db, investigation, user, "blocked", {"publication_id": publication.id, "reason": publication.error})
        db.commit()
        return {"status": publication.status, "error": publication.error}
    client = None
    try:
        client = GitHubClient(settings.github_token, publication.repository, publication.base_branch)
        if not publication.base_sha:
            publication.base_sha = client.ref(publication.base_branch)
            db.commit()  # Persist before external mutations, for safe retry.
            investigation = investigation_for(db, user, investigation_id)
            publication = publication_for(db, user, investigation, publication_id)
            if publication.status == "published":
                return {"status": publication.status, "pr_url": publication.pr_url, "pr_number": publication.pr_number}
        marker = "Agent fixture repair " + publication.id
        history = events_for(db, investigation)
        hypothesis = next((e.details for e in reversed(history) if e.event_type == "hypothesis.proposed"), {})
        explanation = str(hypothesis.get("explanation", "Not recorded"))[:3000]
        references = hypothesis.get("supporting_evidence_ids", [])
        reference_text = ", ".join(str(item)[:100] for item in references[:10]) if isinstance(references, list) else "Not recorded"
        body = (f"## Original issue and expected behaviour\n{issue.title}\n\nIssue ID: {issue.id}\nInvestigation ID: {investigation.id}\nExpected behaviour: see the issue and cited investigation evidence.\n\n"
                f"## Root-cause hypothesis (unverified)\n{explanation}\nEvidence IDs: {reference_text}\n\n"
                f"## Proposed change\n{artifact['reasoning']}\nChanged file: app.py\n\n"
                f"## Actual fixture baseline\n```\n{artifact['baseline_output']}\n```\n\n"
                f"## Actual fixture test result\n```\n{artifact['test_output']}\n```\n\n"
                f"## Review and limitations\nIndependently reviewed by an authorised engineer. Fixture results do not prove production resolution. Patch SHA-256: {artifact['digest']}.")
        if SECRET.search(body):
            raise GitHubError("PR text contains a blocked credential pattern")
        result = client.publish(branch=publication.branch, base_sha=publication.base_sha, source=artifact["source"], candidate=artifact["candidate"], marker=marker, title="Investigate: " + issue.title, body=body)
        publication.commit_sha, publication.pr_number, publication.pr_url = result["commit_sha"], result["pr_number"], result["pr_url"]
        publication.pr_state, publication.pr_merged = result["pr_state"], result["pr_merged"]
        publication.status, publication.error = "published", None
        event(db, investigation, user, "pr_created", {"publication_id": publication.id, "pr_url": publication.pr_url, "pr_number": publication.pr_number, "commit_sha": publication.commit_sha})
        if issue.requester_id:
            db.add(InAppNotification(organisation_id=user.organisation_id, issue_id=issue.id, recipient_id=issue.requester_id, deduplication_key="pr-publication:" + publication.id, message="A draft pull request was created for your issue; review and verification are pending."))
        db.commit()
        return {"status": publication.status, "pr_url": publication.pr_url, "pr_number": publication.pr_number}
    except GitHubError as exc:
        publication.status, publication.error = "failed", str(exc)[:500]
        event(db, investigation, user, "failed", {"publication_id": publication.id, "reason": publication.error})
        db.commit()
        return {"status": publication.status, "error": publication.error}
    finally:
        if client:
            client.close()


@router.post("/investigations/{investigation_id}/publications/{publication_id}/refresh")
def refresh_publication(investigation_id: str, publication_id: str, db: DB, user: CurrentUser):
    staff(user)
    investigation = investigation_for(db, user, investigation_id)
    publication = publication_for(db, user, investigation, publication_id)
    if publication.status != "published" or not publication.pr_number:
        raise HTTPException(409, "No published pull request to inspect")
    if publication.repository != settings.github_allowed_repository or not settings.github_token:
        raise HTTPException(503, "GitHub integration is unavailable")
    client = None
    try:
        client = GitHubClient(settings.github_token, publication.repository, publication.base_branch)
        pr = client.pull_request(publication.pr_number)
        if not isinstance(pr, dict) or pr.get("number") != publication.pr_number or pr.get("html_url") != publication.pr_url:
            raise GitHubError("GitHub returned a mismatched pull request")
        state = pr.get("state")
        if state not in {"open", "closed"}:
            raise GitHubError("GitHub returned an invalid pull request status")
        publication.pr_state, publication.pr_merged = state, pr.get("merged_at") is not None
        db.commit()
        return {"state": state, "merged": publication.pr_merged, "pr_url": publication.pr_url}
    except GitHubError:
        raise HTTPException(503, "GitHub status is unavailable")
    finally:
        if client:
            client.close()
