from datetime import datetime, timedelta, timezone
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

import jwt
import httpx
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator
from pwdlib import PasswordHash
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from .config import settings
from .database import get_db
from .models import AuditEvent, Conversation, Investigation, InvestigationApproval, InvestigationEvent, InvestigationJob, Issue, Message, Organisation, User

app = FastAPI(title="Requirement Gathering")
bearer = HTTPBearer()
passwords = PasswordHash.recommended()
DB = Annotated[Session, Depends(get_db)]


class Login(BaseModel):
    organisation_id: str
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)


class TextInput(BaseModel):
    content: str = Field(min_length=1, max_length=12000)

    @field_validator("content")
    @classmethod
    def nonempty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Content must not be blank")
        return value


def current_user(db: DB, credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer)]) -> User:
    try:
        payload = jwt.decode(credentials.credentials, settings.jwt_secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})
        user = db.get(User, payload["sub"])
        if not user:
            raise ValueError("unknown user")
        return user
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(401, "Invalid or expired credentials")


CurrentUser = Annotated[User, Depends(current_user)]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/ai-status")
def ai_status(user: CurrentUser):
    """Check provider availability without disclosing credentials or endpoint details."""
    if not settings.llm_api_key:
        return {"status": "not_configured"}
    try:
        with httpx.Client(timeout=4, trust_env=False, follow_redirects=False) as client:
            response = client.get(settings.llm_base_url.rstrip("/") + "/models", headers={"Authorization": "Bearer " + settings.llm_api_key})
            response.raise_for_status()
            models = response.json().get("data", [])
            if not any(isinstance(model, dict) and model.get("id") == settings.llm_model for model in models):
                return {"status": "model_unavailable"}
    except (httpx.HTTPError, ValueError, AttributeError, TypeError):
        return {"status": "unavailable"}
    return {"status": "ready"}


@app.post("/auth/login")
def login(data: Login, db: DB):
    user = db.scalar(select(User).where(User.organisation_id == data.organisation_id, User.email == data.email.lower()))
    if not user or not passwords.verify(data.password, user.password_hash):
        raise HTTPException(401, "Invalid credentials")
    token = jwt.encode({"sub": user.id, "exp": datetime.now(timezone.utc) + timedelta(hours=8)}, settings.jwt_secret, algorithm="HS256")
    return {"access_token": token, "token_type": "bearer"}


@app.post("/auth/demo")
def demo_login(db: DB):
    """Create/reuse an isolated demo identity only when explicitly enabled."""
    if not settings.demo_mode:
        raise HTTPException(404, "Not found")
    org_id = str(uuid5(NAMESPACE_URL, "agent-review-demo:organisation"))
    user_id = str(uuid5(NAMESPACE_URL, "agent-review-demo:user"))
    user = db.get(User, user_id)
    if user is None:
        try:
            if db.get(Organisation, org_id) is None:
                db.add(Organisation(id=org_id, name="Local demo"))
                db.flush()
            user = User(id=user_id, organisation_id=org_id, email="local-demo@example.invalid", password_hash=passwords.hash(token_urlsafe(32)), role="product_manager")
            db.add(user)
            db.commit()
        except IntegrityError:
            db.rollback()
            user = db.get(User, user_id)
    if user is None or user.organisation_id != org_id or user.email != "local-demo@example.invalid" or user.role != "product_manager":
        raise HTTPException(409, "Demo identity unavailable")
    token = jwt.encode({"sub": user.id, "exp": datetime.now(timezone.utc) + timedelta(hours=8)}, settings.jwt_secret, algorithm="HS256")
    return {"access_token": token, "token_type": "bearer"}


def conversation_for_user(db: Session, user: User, conversation_id: str) -> Conversation:
    query = select(Conversation).join(Issue, Issue.id == Conversation.issue_id).where(Conversation.id == conversation_id, Conversation.organisation_id == user.organisation_id, Issue.organisation_id == user.organisation_id)
    if user.role not in {"engineer", "product_manager", "admin"}:
        query = query.where(Issue.requester_id == user.id)
    conversation = db.scalar(query)
    if not conversation:
        raise HTTPException(404, "Conversation not found")
    return conversation


@app.post("/conversations", status_code=201)
def create_conversation(data: TextInput, db: DB, user: CurrentUser):
    issue = Issue(organisation_id=user.organisation_id, title=data.content.strip()[:200], requester_id=user.id)
    db.add(issue)
    db.flush()
    conversation = Conversation(organisation_id=user.organisation_id, issue_id=issue.id)
    db.add(conversation)
    db.flush()
    db.add(Message(conversation_id=conversation.id, role="user", content=data.content))
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="issue.created", details={"actor_id": user.id}))
    db.commit()
    return {"id": conversation.id, "issue_id": issue.id}


@app.get("/conversations")
def conversations(db: DB, user: CurrentUser):
    query = select(Conversation).join(Issue, Issue.id == Conversation.issue_id).where(Conversation.organisation_id == user.organisation_id, Issue.organisation_id == user.organisation_id)
    if user.role not in {"engineer", "product_manager", "admin"}:
        query = query.where(Issue.requester_id == user.id)
    rows = db.scalars(query.order_by(Conversation.created_at.desc())).all()
    return [{"id": c.id, "issue_id": c.issue_id} for c in rows]


@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, db: DB, user: CurrentUser):
    conversation = conversation_for_user(db, user, conversation_id)
    messages = db.scalars(select(Message).where(Message.conversation_id == conversation.id).order_by(Message.created_at, Message.id)).all()
    issue = db.scalar(select(Issue).where(Issue.id == conversation.issue_id, Issue.organisation_id == user.organisation_id))
    return {"id": conversation.id, "issue_id": conversation.issue_id, "status": issue.status, "messages": [{"id": m.id, "role": m.role, "content": m.content} for m in messages]}


@app.post("/conversations/{conversation_id}/messages", status_code=201)
def add_message(conversation_id: str, data: TextInput, db: DB, user: CurrentUser):
    conversation = conversation_for_user(db, user, conversation_id)
    db.execute(select(Conversation.id).where(Conversation.id == conversation.id).with_for_update()).first()
    message = Message(conversation_id=conversation.id, role="user", content=data.content)
    db.add(message)
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=conversation.issue_id, event_type="message.created", details={"actor_id": user.id}))
    db.commit()
    return {"id": message.id}


@app.post("/issues/{issue_id}/investigations", status_code=201)
def create_investigation(issue_id: str, db: DB, user: CurrentUser):
    if user.role not in {"engineer", "admin"}:
        raise HTTPException(403, "Engineer or admin role required")
    issue = db.scalar(select(Issue).where(Issue.id == issue_id, Issue.organisation_id == user.organisation_id))
    if not issue:
        raise HTTPException(404, "Issue not found")
    investigation = Investigation(organisation_id=user.organisation_id, issue_id=issue.id)
    db.add(investigation)
    db.flush()
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="created", details={"actor_id": user.id, "note": "An engineer can explicitly select the collection test fixture."}))
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="investigation.created", details={"actor_id": user.id, "investigation_id": investigation.id}))
    db.commit()
    return {"id": investigation.id, "status": investigation.status}


@app.get("/investigations/{investigation_id}")
def get_investigation(investigation_id: str, db: DB, user: CurrentUser):
    investigation = db.scalar(select(Investigation).where(Investigation.id == investigation_id, Investigation.organisation_id == user.organisation_id))
    if not investigation:
        raise HTTPException(404, "Investigation not found")
    issue = db.scalar(select(Issue).where(Issue.id == investigation.issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None or (user.role not in {"engineer", "product_manager", "admin"} and issue.requester_id != user.id):
        raise HTTPException(404, "Investigation not found")
    events = db.scalars(select(InvestigationEvent).where(InvestigationEvent.investigation_id == investigation.id).order_by(InvestigationEvent.created_at, InvestigationEvent.id)).all()
    approvals = db.scalars(select(InvestigationApproval).where(InvestigationApproval.investigation_id == investigation.id).order_by(InvestigationApproval.created_at)).all()
    job = db.scalar(select(InvestigationJob).where(InvestigationJob.investigation_id == investigation.id))
    return {"id": investigation.id, "issue_id": investigation.issue_id, "status": investigation.status, "job": {"status": job.status, "attempts": job.attempts, "last_error": job.last_error, "due_at": job.due_at} if job else None, "events": [{"type": event.event_type, "details": event.details, "created_at": event.created_at} for event in events], "approvals": [{"id": a.id, "action": a.action, "artifact_sha256": a.artifact_sha256, "status": a.status, "comment": a.comment} for a in approvals]}


@app.get("/issues/{issue_id}/investigations")
def list_investigations(issue_id: str, db: DB, user: CurrentUser):
    issue = db.scalar(select(Issue).where(Issue.id == issue_id, Issue.organisation_id == user.organisation_id))
    if issue is None:
        raise HTTPException(404, "Issue not found")
    if user.role not in {"engineer", "product_manager", "admin"} and issue.requester_id != user.id:
        raise HTTPException(404, "Issue not found")
    rows = db.scalars(select(Investigation).where(Investigation.issue_id == issue.id, Investigation.organisation_id == user.organisation_id).order_by(Investigation.created_at.desc())).all()
    return [{"id": row.id, "status": row.status} for row in rows]


class ApprovalRequest(BaseModel):
    action: Literal["publish_pull_request"]
    artifact_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class ApprovalDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    comment: str = Field(default="", max_length=4000)


def scoped_investigation(db: Session, user: User, investigation_id: str) -> Investigation:
    investigation = db.scalar(select(Investigation).where(Investigation.id == investigation_id, Investigation.organisation_id == user.organisation_id))
    if investigation is None:
        raise HTTPException(404, "Investigation not found")
    return investigation


@app.post("/investigations/{investigation_id}/approvals", status_code=201)
def request_approval(investigation_id: str, data: ApprovalRequest, db: DB, user: CurrentUser):
    if user.role not in {"engineer", "admin"}:
        raise HTTPException(403, "Engineer or admin role required")
    investigation = scoped_investigation(db, user, investigation_id)
    approval = InvestigationApproval(investigation_id=investigation.id, requested_by=user.id, action=data.action, artifact_sha256=data.artifact_sha256)
    db.add(approval)
    db.flush()
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="approval.requested", details={"approval_id": approval.id, "actor_id": user.id, "action": data.action, "artifact_sha256": data.artifact_sha256}))
    db.commit()
    return {"id": approval.id, "status": approval.status}


@app.post("/investigations/{investigation_id}/approvals/{approval_id}/decision")
def decide_approval(investigation_id: str, approval_id: str, data: ApprovalDecision, db: DB, user: CurrentUser):
    if user.role not in {"engineer", "admin"}:
        raise HTTPException(403, "Engineer or admin role required")
    investigation = scoped_investigation(db, user, investigation_id)
    result = db.execute(update(InvestigationApproval).where(InvestigationApproval.id == approval_id, InvestigationApproval.investigation_id == investigation.id, InvestigationApproval.status == "pending", InvestigationApproval.requested_by != user.id).values(status=data.decision, decided_by=user.id, comment=data.comment))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "Approval is unavailable, already decided, or requested by you")
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="approval." + data.decision, details={"approval_id": approval_id, "actor_id": user.id, "comment": data.comment}))
    db.commit()
    return {"id": approval_id, "status": data.decision}


from .product_api import router as product_router
app.include_router(product_router)
from .ownership_api import router as ownership_router
app.include_router(ownership_router)
from .knowledge_api import router as knowledge_router
app.include_router(knowledge_router)
from .orchestrator_api import router as orchestrator_router
app.include_router(orchestrator_router)
from .tool_api import router as tool_router
app.include_router(tool_router)
from .investigation_api import router as investigation_router
app.include_router(investigation_router)
from .publication_api import router as publication_router
app.include_router(publication_router)
from .duplicate_api import router as duplicate_router
app.include_router(duplicate_router)
from .operational_api import router as operational_router
app.include_router(operational_router)
