"""Issue ownership lifecycle and human-attested verification."""
from typing import Literal
from datetime import timedelta
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from .main import DB, CurrentUser
from .models import AuditEvent, FollowUpJob, InAppNotification, Issue, IssueVerification, User, now

router = APIRouter()
TRANSITIONS = {
    "gathering": {"investigating", "awaiting_information", "in_progress", "blocked", "escalated"},
    "investigating": {"awaiting_information", "in_progress", "blocked", "awaiting_approval", "escalated"},
    "awaiting_information": {"gathering", "investigating", "in_progress", "escalated"},
    "awaiting_approval": {"in_progress", "blocked", "escalated"},
    "in_progress": {"blocked", "awaiting_review", "awaiting_deployment", "verification_pending", "escalated"},
    "blocked": {"investigating", "in_progress", "awaiting_information", "awaiting_approval", "escalated"},
    "awaiting_review": {"in_progress", "blocked", "awaiting_deployment", "escalated"},
    "awaiting_deployment": {"in_progress", "blocked", "verification_pending", "escalated"},
    "verification_pending": {"in_progress", "blocked", "escalated"},
    "reopened": {"investigating", "in_progress", "awaiting_information", "escalated"},
    "escalated": {"investigating", "in_progress", "blocked", "awaiting_information"},
}


class TransitionInput(BaseModel):
    status: str = Field(min_length=1, max_length=32)
    reason: str = Field(min_length=1, max_length=4000)

    @field_validator("reason")
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError("Reason is required")
        return value


class VerificationInput(BaseModel):
    kind: Literal["technical", "business", "requester"]
    outcome: Literal["passed", "failed", "resolved", "not_resolved", "partially_resolved", "need_more_information"]
    evidence: str = Field(min_length=1, max_length=4000)


def scoped_issue(db, user, issue_id, lock=False):
    query = select(Issue).where(Issue.id == issue_id, Issue.organisation_id == user.organisation_id)
    if lock:
        query = query.with_for_update()
    issue = db.scalar(query)
    if issue is None or (user.role not in {"engineer", "product_manager", "admin"} and issue.requester_id != user.id):
        raise HTTPException(404, "Issue not found")
    return issue


def staff(user):
    if user.role not in {"engineer", "product_manager", "admin"}:
        raise HTTPException(403, "Staff role required")


def event(db, issue, actor, event_type, details):
    entry = AuditEvent(organisation_id=issue.organisation_id, issue_id=issue.id, event_type=event_type, details={"actor_id": actor.id, **details})
    db.add(entry)
    db.flush()
    return entry


def notify(db, issue, recipient_id, event_id, message):
    if recipient_id:
        db.add(InAppNotification(organisation_id=issue.organisation_id, issue_id=issue.id, recipient_id=recipient_id, deduplication_key="issue-event:" + event_id, message=message))


@router.get("/issues/{issue_id}/ownership")
def ownership(issue_id: str, db: DB, user: CurrentUser):
    issue = scoped_issue(db, user, issue_id)
    events = db.scalars(select(AuditEvent).where(AuditEvent.issue_id == issue.id, AuditEvent.organisation_id == user.organisation_id).order_by(AuditEvent.created_at, AuditEvent.id)).all()
    checks = db.scalars(select(IssueVerification).where(IssueVerification.issue_id == issue.id).order_by(IssueVerification.created_at, IssueVerification.id)).all()
    return {"issue_id": issue.id, "status": issue.status, "requester_id": issue.requester_id, "owner_id": issue.owner_id, "verification_cycle": issue.verification_cycle, "events": [{"type": e.event_type, "details": e.details, "created_at": e.created_at} for e in events], "verifications": [{"kind": v.kind, "outcome": v.outcome, "evidence": v.evidence, "actor_id": v.actor_id, "cycle": v.cycle, "created_at": v.created_at} for v in checks]}


class OwnerInput(BaseModel):
    owner_id: str


@router.put("/issues/{issue_id}/owner")
def assign_owner(issue_id: str, data: OwnerInput, db: DB, user: CurrentUser):
    staff(user)
    issue = scoped_issue(db, user, issue_id, lock=True)
    owner = db.scalar(select(User).where(User.id == data.owner_id, User.organisation_id == user.organisation_id, User.role.in_(["engineer", "product_manager", "admin"])))
    if owner is None:
        raise HTTPException(422, "Owner must be staff in the same organisation")
    issue.owner_id = owner.id
    entry = event(db, issue, user, "owner.assigned", {"owner_id": owner.id})
    notify(db, issue, owner.id, entry.id, "You have been assigned an issue.")
    db.commit()
    return {"owner_id": owner.id}


@router.post("/issues/{issue_id}/transitions")
def transition(issue_id: str, data: TransitionInput, db: DB, user: CurrentUser):
    staff(user)
    issue = scoped_issue(db, user, issue_id, lock=True)
    if data.status not in TRANSITIONS.get(issue.status, set()):
        raise HTTPException(409, "Invalid issue transition")
    previous = issue.status
    issue.status = data.status
    entry = event(db, issue, user, "status.changed", {"from": previous, "to": data.status, "reason": data.reason})
    notify(db, issue, issue.requester_id, entry.id, f"Issue status changed from {previous} to {data.status}.")
    db.commit()
    return {"status": issue.status}


@router.post("/issues/{issue_id}/verification", status_code=201)
def verify(issue_id: str, data: VerificationInput, db: DB, user: CurrentUser):
    issue = scoped_issue(db, user, issue_id, lock=True)
    if issue.status != "verification_pending":
        raise HTTPException(409, "Issue is not awaiting verification")
    if not data.evidence.strip():
        raise HTTPException(422, "Evidence or explanation is required")
    if data.kind == "requester":
        if issue.requester_id != user.id:
            raise HTTPException(403, "Only the requester can confirm the outcome")
        if data.outcome not in {"resolved", "not_resolved", "partially_resolved", "need_more_information"}:
            raise HTTPException(422, "Invalid requester outcome")
    else:
        staff(user)
        if data.outcome not in {"passed", "failed"}:
            raise HTTPException(422, "Invalid verification outcome")
    db.add(IssueVerification(issue_id=issue.id, cycle=issue.verification_cycle, kind=data.kind, outcome=data.outcome, evidence=data.evidence, actor_id=user.id))
    entry = event(db, issue, user, "verification.recorded", {"kind": data.kind, "outcome": data.outcome, "cycle": issue.verification_cycle})
    if data.outcome in {"failed", "not_resolved", "partially_resolved"}:
        issue.status = "reopened"
        entry = event(db, issue, user, "issue.reopened", {"reason": data.outcome, "cycle": issue.verification_cycle})
        issue.verification_cycle += 1
        notify(db, issue, issue.owner_id, entry.id, "An issue was reopened after verification.")
    db.commit()
    return {"status": issue.status, "cycle": issue.verification_cycle}


@router.post("/issues/{issue_id}/close")
def close(issue_id: str, db: DB, user: CurrentUser):
    staff(user)
    issue = scoped_issue(db, user, issue_id, lock=True)
    if issue.status != "verification_pending":
        raise HTTPException(409, "Issue is not awaiting verification")
    checks = db.scalars(select(IssueVerification).where(IssueVerification.issue_id == issue.id, IssueVerification.cycle == issue.verification_cycle).order_by(IssueVerification.created_at.desc(), IssueVerification.id.desc())).all()
    latest = {}
    for check in checks:
        latest.setdefault(check.kind, check.outcome)
    if any(latest.get(kind) != expected for kind, expected in (("technical", "passed"), ("business", "passed"), ("requester", "resolved"))):
        raise HTTPException(409, "Technical, business and requester verification are required")
    issue.status = "closed"
    entry = event(db, issue, user, "issue.closed", {"cycle": issue.verification_cycle})
    notify(db, issue, issue.requester_id, entry.id, "The verified issue has been closed.")
    db.commit()
    return {"status": "closed"}


@router.post("/issues/{issue_id}/reopen")
def reopen(issue_id: str, data: TransitionInput, db: DB, user: CurrentUser):
    issue = scoped_issue(db, user, issue_id, lock=True)
    if user.id != issue.requester_id and user.role not in {"engineer", "product_manager", "admin"}:
        raise HTTPException(403, "Requester or staff role required")
    if issue.status != "closed" or data.status != "reopened":
        raise HTTPException(409, "Only closed issues can be reopened")
    issue.status = "reopened"
    issue.verification_cycle += 1
    entry = event(db, issue, user, "issue.reopened", {"reason": data.reason, "cycle": issue.verification_cycle})
    notify(db, issue, issue.owner_id, entry.id, "A closed issue was reopened.")
    db.commit()
    return {"status": issue.status, "cycle": issue.verification_cycle}


@router.get("/notifications")
def notifications(db: DB, user: CurrentUser):
    items = db.scalars(select(InAppNotification).where(InAppNotification.recipient_id == user.id, InAppNotification.organisation_id == user.organisation_id).order_by(InAppNotification.created_at.desc())).all()
    return [{"id": n.id, "issue_id": n.issue_id, "message": n.message, "created_at": n.created_at, "read_at": n.read_at} for n in items]


@router.post("/notifications/{notification_id}/read")
def read_notification(notification_id: str, db: DB, user: CurrentUser):
    notification = db.scalar(select(InAppNotification).where(InAppNotification.id == notification_id, InAppNotification.recipient_id == user.id, InAppNotification.organisation_id == user.organisation_id))
    if notification is None:
        raise HTTPException(404, "Notification not found")
    if notification.read_at is None:
        notification.read_at = now()
        db.commit()
    return {"read_at": notification.read_at}


class FollowUpInput(BaseModel):
    recipient_id: str
    message: str = Field(min_length=1, max_length=2000)
    delay_minutes: int = Field(ge=1, le=10080)


@router.post("/issues/{issue_id}/follow-ups", status_code=201)
def schedule_follow_up(issue_id: str, data: FollowUpInput, db: DB, user: CurrentUser):
    staff(user)
    issue = scoped_issue(db, user, issue_id, lock=True)
    if issue.status == "closed":
        raise HTTPException(409, "Closed issues cannot receive follow-ups")
    if data.recipient_id not in {issue.requester_id, issue.owner_id} or not data.message.strip():
        raise HTTPException(422, "Recipient must be the requester or assigned owner and message must not be blank")
    existing = db.scalar(select(FollowUpJob.id).where(FollowUpJob.issue_id == issue.id, FollowUpJob.recipient_id == data.recipient_id, FollowUpJob.status == "pending").limit(1))
    if existing:
        raise HTTPException(409, "A follow-up is already pending for this recipient")
    job = FollowUpJob(organisation_id=user.organisation_id, issue_id=issue.id, recipient_id=data.recipient_id, message=data.message, due_at=now() + timedelta(minutes=data.delay_minutes), created_by=user.id)
    db.add(job)
    db.flush()
    event(db, issue, user, "follow_up.scheduled", {"job_id": job.id, "recipient_id": data.recipient_id, "due_at": job.due_at.isoformat()})
    db.commit()
    return {"id": job.id, "status": job.status, "due_at": job.due_at}


@router.get("/issues/{issue_id}/follow-ups")
def list_follow_ups(issue_id: str, db: DB, user: CurrentUser):
    issue = scoped_issue(db, user, issue_id)
    jobs = db.scalars(select(FollowUpJob).where(FollowUpJob.issue_id == issue.id, FollowUpJob.organisation_id == user.organisation_id).order_by(FollowUpJob.created_at.desc())).all()
    return [{"id": job.id, "recipient_id": job.recipient_id, "message": job.message, "due_at": job.due_at, "status": job.status} for job in jobs]
