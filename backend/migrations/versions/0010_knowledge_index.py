"""PostgreSQL full-text and vector index for knowledge chunks."""
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE TABLE knowledge_chunks (id VARCHAR(36) PRIMARY KEY, document_id VARCHAR(36) NOT NULL REFERENCES knowledge_documents(id), version INTEGER NOT NULL, chunk_index INTEGER NOT NULL, content TEXT NOT NULL, embedding vector(1536) NOT NULL, UNIQUE(document_id, version, chunk_index))")
    op.execute("CREATE INDEX knowledge_chunks_document_idx ON knowledge_chunks(document_id, version)")
    op.execute("CREATE INDEX knowledge_chunks_fts_idx ON knowledge_chunks USING gin (to_tsvector('simple', content))")


def downgrade():
    op.execute("DROP TABLE knowledge_chunks")
