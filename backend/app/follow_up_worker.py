"""Persistent, transactional in-app follow-up delivery worker."""
import logging
import time
from sqlalchemy import select
from .database import Session
from .models import AuditEvent, FollowUpJob, InAppNotification, Issue, now

log = logging.getLogger(__name__)


def process_one(db) -> bool:
    job = db.scalar(select(FollowUpJob).where(FollowUpJob.status == "pending", FollowUpJob.due_at <= now()).order_by(FollowUpJob.due_at, FollowUpJob.id).with_for_update(skip_locked=True).limit(1))
    if job is None:
        return False
    issue = db.scalar(select(Issue).where(Issue.id == job.issue_id, Issue.organisation_id == job.organisation_id).with_for_update())
    if issue is None or issue.status == "closed" or job.recipient_id not in {issue.requester_id, issue.owner_id}:
        job.status = "cancelled"
    else:
        db.add(InAppNotification(organisation_id=job.organisation_id, issue_id=job.issue_id, recipient_id=job.recipient_id, deduplication_key="follow-up:" + job.id, message=job.message))
        db.add(AuditEvent(organisation_id=job.organisation_id, issue_id=job.issue_id, event_type="follow_up.delivered", details={"job_id": job.id, "recipient_id": job.recipient_id, "channel": "in_app"}))
        job.status = "delivered"
    db.commit()
    return True


def main():
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            with Session() as db:
                processed = process_one(db)
        except Exception as exc:
            log.error("Follow-up worker failed (%s); transaction rolled back", type(exc).__name__)
            processed = False
        if not processed:
            time.sleep(10)


if __name__ == "__main__":
    main()
