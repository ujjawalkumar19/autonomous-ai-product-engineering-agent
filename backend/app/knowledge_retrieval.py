"""PostgreSQL hybrid retrieval; input is data, not model instructions."""
import math
from uuid import uuid4
from sqlalchemy import text
from .config import settings
from .llm import client


def chunks(content: str, size: int = 1800, overlap: int = 200):
    if size <= 0 or overlap < 0 or overlap >= size:
        raise ValueError("Invalid chunk configuration")
    return [content[i:i + size] for i in range(0, len(content), size - overlap) if content[i:i + size].strip()]


def embed(texts: list[str]) -> list[list[float]]:
    response = client().embeddings.create(model=settings.embedding_model, input=texts, dimensions=1536)
    vectors = [item.embedding for item in sorted(response.data, key=lambda item: item.index)]
    if len(vectors) != len(texts) or any(len(v) != 1536 or not all(math.isfinite(n) for n in v) for v in vectors):
        raise ValueError("Invalid embedding response")
    return vectors


def vector_literal(vector):
    if len(vector) != 1536 or not all(math.isfinite(n) for n in vector):
        raise ValueError("Invalid embedding")
    return "[" + ",".join(str(float(n)) for n in vector) + "]"


def replace_index(db, document_id: str, version: int, content: str):
    parts = chunks(content)
    if len(parts) > 70:
        raise ValueError("Document has too many chunks")
    vectors = embed(parts)
    db.execute(text("DELETE FROM knowledge_chunks WHERE document_id = :document_id AND version = :version"), {"document_id": document_id, "version": version})
    for index, (part, vector) in enumerate(zip(parts, vectors, strict=True)):
        db.execute(text("INSERT INTO knowledge_chunks (id, document_id, version, chunk_index, content, embedding) VALUES (:id, :document_id, :version, :chunk_index, :content, CAST(:embedding AS vector))"), {"id": str(uuid4()), "document_id": document_id, "version": version, "chunk_index": index, "content": part, "embedding": vector_literal(vector)})
    return len(parts)


def hybrid_search(db, organisation_id: str, staff: bool, query: str, vector: list[float]):
    """Rank both keyword and dense candidates using reciprocal-rank fusion."""
    statement = text("""
        WITH eligible AS (
          SELECT c.id, c.content, c.embedding, d.id AS document_id, d.title, d.category, v.number, v.source_reference
          FROM knowledge_chunks c JOIN knowledge_documents d ON d.id = c.document_id
          JOIN knowledge_versions v ON v.document_id = d.id AND v.number = c.version
          WHERE d.organisation_id = :organisation_id AND d.status = 'approved'
            AND c.version = d.current_version AND (:staff OR d.visibility = 'organisation')
        ), dense AS (
          SELECT id, row_number() OVER (ORDER BY embedding <=> CAST(:embedding AS vector), id) AS rank
          FROM eligible ORDER BY embedding <=> CAST(:embedding AS vector), id LIMIT 30
        ), lexical AS (
          SELECT id, row_number() OVER (ORDER BY ts_rank_cd(to_tsvector('simple', content), websearch_to_tsquery('simple', :query)) DESC, id) AS rank
          FROM eligible WHERE to_tsvector('simple', content) @@ websearch_to_tsquery('simple', :query)
          ORDER BY rank LIMIT 30
        )
        SELECT e.document_id, e.title, e.category, e.number, e.source_reference, e.content,
          COALESCE(1.0 / (60 + d.rank), 0) + COALESCE(1.0 / (60 + l.rank), 0) AS score
        FROM eligible e LEFT JOIN dense d ON d.id = e.id LEFT JOIN lexical l ON l.id = e.id
        WHERE d.id IS NOT NULL OR l.id IS NOT NULL ORDER BY score DESC, e.id LIMIT 20
    """)
    return [dict(row) for row in db.execute(statement, {"organisation_id": organisation_id, "staff": staff, "query": query, "embedding": vector_literal(vector)}).mappings()]
