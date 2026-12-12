from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import AuditEvent, Conversation, Investigation, InvestigationEvent, Issue, Message, User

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


@app.post("/auth/login")
def login(data: Login, db: DB):
    user = db.scalar(select(User).where(User.organisation_id == data.organisation_id, User.email == data.email.lower()))
    if not user or not passwords.verify(data.password, user.password_hash):
        raise HTTPException(401, "Invalid credentials")
    token = jwt.encode({"sub": user.id, "exp": datetime.now(timezone.utc) + timedelta(hours=8)}, settings.jwt_secret, algorithm="HS256")
    return {"access_token": token, "token_type": "bearer"}


def conversation_for_user(db: Session, user: User, conversation_id: str) -> Conversation:
    conversation = db.scalar(select(Conversation).where(Conversation.id == conversation_id, Conversation.organisation_id == user.organisation_id))
    if not conversation:
        raise HTTPException(404, "Conversation not found")
    return conversation


@app.post("/conversations", status_code=201)
def create_conversation(data: TextInput, db: DB, user: CurrentUser):
    issue = Issue(organisation_id=user.organisation_id, title=data.content.strip()[:200])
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
    rows = db.scalars(select(Conversation).where(Conversation.organisation_id == user.organisation_id).order_by(Conversation.created_at.desc())).all()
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
    db.add(InvestigationEvent(investigation_id=investigation.id, event_type="created", details={"actor_id": user.id, "note": "Investigation execution is not yet available."}))
    db.add(AuditEvent(organisation_id=user.organisation_id, issue_id=issue.id, event_type="investigation.created", details={"actor_id": user.id, "investigation_id": investigation.id}))
    db.commit()
    return {"id": investigation.id, "status": investigation.status}


@app.get("/investigations/{investigation_id}")
def get_investigation(investigation_id: str, db: DB, user: CurrentUser):
    investigation = db.scalar(select(Investigation).where(Investigation.id == investigation_id, Investigation.organisation_id == user.organisation_id))
    if not investigation:
        raise HTTPException(404, "Investigation not found")
    events = db.scalars(select(InvestigationEvent).where(InvestigationEvent.investigation_id == investigation.id).order_by(InvestigationEvent.created_at, InvestigationEvent.id)).all()
    return {"id": investigation.id, "issue_id": investigation.issue_id, "status": investigation.status, "events": [{"type": event.event_type, "details": event.details, "created_at": event.created_at} for event in events]}
