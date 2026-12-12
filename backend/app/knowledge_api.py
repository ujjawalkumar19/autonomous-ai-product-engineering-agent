"""Organisation-scoped knowledge storage and evidence retrieval."""
import hashlib
from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import or_, select, update

from .main import DB, CurrentUser
from .models import KnowledgeDocument, KnowledgeEvent, KnowledgeFeedback, KnowledgeVersion
from .knowledge_retrieval import embed, hybrid_search, replace_index

router = APIRouter(prefix="/knowledge")
STAFF = {"engineer", "product_manager", "admin"}


class KnowledgeInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    category: Literal["bug", "documentation", "prd", "issue", "policy", "feedback"]
    visibility: Literal["organisation", "staff"]
    content: str = Field(min_length=1, max_length=100000)
    source_reference: str = Field(min_length=1, max_length=1000)

    @field_validator("title", "content", "source_reference")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Value cannot be blank")
        return value


class RevisionInput(BaseModel):
    expected_version: int = Field(ge=1)
    content: str = Field(min_length=1, max_length=100000)
    source_reference: str = Field(min_length=1, max_length=1000)
    reason: str = Field(min_length=1, max_length=4000)


class StatusInput(BaseModel):
    expected_version: int = Field(ge=1)
    status: Literal["approved", "superseded", "outdated", "rejected"]
    reason: str = Field(min_length=1, max_length=4000)


class FeedbackInput(BaseModel):
    original_decision: str = Field(min_length=1, max_length=4000)
    correction: str = Field(min_length=1, max_length=4000)
    reason: str = Field(min_length=1, max_length=4000)
    evidence: str = Field(min_length=1, max_length=4000)


class FeedbackReview(BaseModel):
    decision: Literal["approved", "rejected"]


def editor(user):
    if user.role not in STAFF:
        raise HTTPException(403, "Staff role required")


def document_for(db, user, document_id, lock=False):
    query = select(KnowledgeDocument).where(KnowledgeDocument.id == document_id, KnowledgeDocument.organisation_id == user.organisation_id)
    if user.role not in STAFF:
        query = query.where(KnowledgeDocument.visibility == "organisation", KnowledgeDocument.status == "approved")
    if lock:
        query = query.with_for_update()
    document = db.scalar(query)
    if document is None:
        raise HTTPException(404, "Knowledge document not found")
    return document


def add_event(db, doc, user, kind, details):
    db.add(KnowledgeEvent(document_id=doc.id, actor_id=user.id, event_type=kind, details=details))


def digest(content):
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


@router.post("/documents", status_code=201)
def create_document(data: KnowledgeInput, db: DB, user: CurrentUser):
    editor(user)
    doc = KnowledgeDocument(organisation_id=user.organisation_id, title=data.title, category=data.category, visibility=data.visibility, created_by=user.id)
    db.add(doc)
    db.flush()
    db.add(KnowledgeVersion(document_id=doc.id, number=1, content=data.content, source_reference=data.source_reference, content_sha256=digest(data.content), author_id=user.id, reason="Initial ingestion"))
    add_event(db, doc, user, "document.created", {"version": 1})
    db.commit()
    return {"id": doc.id, "status": doc.status, "version": 1}


@router.get("/documents")
def list_documents(db: DB, user: CurrentUser):
    query = select(KnowledgeDocument).where(KnowledgeDocument.organisation_id == user.organisation_id)
    if user.role not in STAFF:
        query = query.where(KnowledgeDocument.visibility == "organisation", KnowledgeDocument.status == "approved")
    docs = db.scalars(query.order_by(KnowledgeDocument.created_at.desc()).limit(100)).all()
    return [{"id": d.id, "title": d.title, "category": d.category, "status": d.status, "visibility": d.visibility, "version": d.current_version} for d in docs]


@router.get("/search")
def search(db: DB, user: CurrentUser, q: str = Query(min_length=2, max_length=200)):
    # Escape LIKE metacharacters. This is a lexical fallback, not semantic search.
    term = q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    if len(term) < 2:
        raise HTTPException(422, "Search query is too short")
    query = select(KnowledgeDocument, KnowledgeVersion).join(KnowledgeVersion, (KnowledgeVersion.document_id == KnowledgeDocument.id) & (KnowledgeVersion.number == KnowledgeDocument.current_version)).where(KnowledgeDocument.organisation_id == user.organisation_id, KnowledgeDocument.status == "approved", or_(KnowledgeDocument.title.ilike(f"%{term}%", escape="\\"), KnowledgeVersion.content.ilike(f"%{term}%", escape="\\")))
    if user.role not in STAFF:
        query = query.where(KnowledgeDocument.visibility == "organisation")
    rows = db.execute(query.order_by(KnowledgeDocument.created_at.desc()).limit(20)).all()
    return {"mode": "lexical", "results": [{"id": d.id, "title": d.title, "category": d.category, "status": d.status, "version": v.number, "source_reference": v.source_reference, "excerpt": v.content[:1000], "notice": "Approved source; relevance, freshness and truth require independent review."} for d, v in rows]}


@router.get("/documents/{document_id}")
def get_document(document_id: str, db: DB, user: CurrentUser):
    doc = document_for(db, user, document_id)
    versions = db.scalars(select(KnowledgeVersion).where(KnowledgeVersion.document_id == doc.id).order_by(KnowledgeVersion.number)).all()
    feedback_query = select(KnowledgeFeedback).where(KnowledgeFeedback.document_id == doc.id)
    if user.role not in STAFF:
        feedback_query = feedback_query.where(KnowledgeFeedback.status == "approved")
    feedback = db.scalars(feedback_query.order_by(KnowledgeFeedback.created_at)).all()
    events = db.scalars(select(KnowledgeEvent).where(KnowledgeEvent.document_id == doc.id).order_by(KnowledgeEvent.created_at)).all() if user.role in STAFF else []
    visible_versions = versions if user.role in STAFF else [v for v in versions if v.number == doc.current_version]
    return {"id": doc.id, "title": doc.title, "category": doc.category, "visibility": doc.visibility, "status": doc.status, "version": doc.current_version, "versions": [{"number": v.number, "content": v.content, "source_reference": v.source_reference, "sha256": v.content_sha256, "reason": v.reason, "created_at": v.created_at} for v in visible_versions], "feedback": [{"id": f.id, "version": f.version, "original_decision": f.original_decision, "correction": f.correction, "reason": f.reason, "evidence": f.evidence, "status": f.status} for f in feedback], "events": [{"type": e.event_type, "details": e.details, "created_at": e.created_at} for e in events]}


@router.post("/documents/{document_id}/versions", status_code=201)
def revise(document_id: str, data: RevisionInput, db: DB, user: CurrentUser):
    editor(user)
    doc = document_for(db, user, document_id, lock=True)
    if not all(value.strip() for value in (data.content, data.source_reference, data.reason)):
        raise HTTPException(422, "Content, source and reason are required")
    if doc.current_version != data.expected_version:
        raise HTTPException(409, "Document changed; reload before editing")
    current = db.scalar(select(KnowledgeVersion).where(KnowledgeVersion.document_id == doc.id, KnowledgeVersion.number == doc.current_version))
    if digest(data.content) == current.content_sha256 and data.source_reference == current.source_reference:
        raise HTTPException(409, "Content and source are unchanged")
    doc.current_version += 1
    doc.status = "draft"
    db.add(KnowledgeVersion(document_id=doc.id, number=doc.current_version, content=data.content, source_reference=data.source_reference, content_sha256=digest(data.content), author_id=user.id, reason=data.reason))
    add_event(db, doc, user, "version.created", {"version": doc.current_version, "reason": data.reason})
    db.commit()
    return {"version": doc.current_version, "status": doc.status}


@router.post("/documents/{document_id}/status")
def change_status(document_id: str, data: StatusInput, db: DB, user: CurrentUser):
    editor(user)
    doc = document_for(db, user, document_id, lock=True)
    if doc.current_version != data.expected_version:
        raise HTTPException(409, "Document changed; reload before review")
    current = db.scalar(select(KnowledgeVersion).where(KnowledgeVersion.document_id == doc.id, KnowledgeVersion.number == doc.current_version))
    if data.status == "approved" and (doc.status != "draft" or current.author_id == user.id):
        raise HTTPException(409, "A different reviewer must approve a draft")
    if data.status != "approved" and doc.status not in {"draft", "approved"}:
        raise HTTPException(409, "Invalid knowledge status transition")
    if not data.reason.strip():
        raise HTTPException(422, "Reason is required")
    doc.status = data.status
    add_event(db, doc, user, "status.changed", {"version": doc.current_version, "status": data.status, "reason": data.reason})
    db.commit()
    return {"status": doc.status, "version": doc.current_version}


@router.post("/documents/{document_id}/feedback", status_code=201)
def submit_feedback(document_id: str, data: FeedbackInput, db: DB, user: CurrentUser):
    doc = document_for(db, user, document_id)
    if not all(v.strip() for v in data.model_dump().values()):
        raise HTTPException(422, "Feedback fields cannot be blank")
    feedback = KnowledgeFeedback(document_id=doc.id, version=doc.current_version, submitted_by=user.id, **data.model_dump())
    db.add(feedback)
    db.flush()
    add_event(db, doc, user, "feedback.submitted", {"feedback_id": feedback.id, "version": doc.current_version})
    db.commit()
    return {"id": feedback.id, "status": feedback.status}


@router.post("/documents/{document_id}/feedback/{feedback_id}/review")
def review_feedback(document_id: str, feedback_id: str, data: FeedbackReview, db: DB, user: CurrentUser):
    editor(user)
    doc = document_for(db, user, document_id)
    result = db.execute(update(KnowledgeFeedback).where(KnowledgeFeedback.id == feedback_id, KnowledgeFeedback.document_id == doc.id, KnowledgeFeedback.status == "pending", KnowledgeFeedback.submitted_by != user.id).values(status=data.decision, reviewed_by=user.id))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(409, "Feedback is unavailable, already reviewed, or submitted by you")
    add_event(db, doc, user, "feedback.reviewed", {"feedback_id": feedback_id, "decision": data.decision})
    db.commit()
    return {"status": data.decision}


@router.post("/documents/{document_id}/index")
def index_document(document_id: str, db: DB, user: CurrentUser):
    editor(user)
    doc = document_for(db, user, document_id, lock=True)
    if db.get_bind().dialect.name != "postgresql":
        raise HTTPException(503, "Vector indexing requires PostgreSQL with pgvector")
    current = db.scalar(select(KnowledgeVersion).where(KnowledgeVersion.document_id == doc.id, KnowledgeVersion.number == doc.current_version))
    try:
        count = replace_index(db, doc.id, doc.current_version, current.content)
        add_event(db, doc, user, "index.completed", {"version": doc.current_version, "chunks": count})
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(503, "Embedding or indexing failed; no index change was saved")
    return {"version": current.number, "chunks": count}


@router.get("/hybrid-search")
def hybrid(db: DB, user: CurrentUser, q: str = Query(min_length=2, max_length=200)):
    if len(q.strip()) < 2:
        raise HTTPException(422, "Search query is too short")
    if db.get_bind().dialect.name != "postgresql":
        raise HTTPException(503, "Hybrid retrieval requires PostgreSQL with pgvector; lexical search remains available")
    try:
        vector = embed([q])[0]
        results = hybrid_search(db, user.organisation_id, user.role in STAFF, q, vector)
    except Exception:
        db.rollback()
        raise HTTPException(503, "Hybrid retrieval unavailable; lexical search remains available")
    return {"mode": "hybrid", "results": [{"id": r["document_id"], "title": r["title"], "category": r["category"], "version": r["number"], "source_reference": r["source_reference"], "excerpt": r["content"], "score": float(r["score"]), "notice": "Candidate evidence only; verify relevance, freshness and truth."} for r in results]}
