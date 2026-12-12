"""Add organisation knowledge, immutable versions and reviewed feedback."""
from alembic import op
import sqlalchemy as sa
revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("knowledge_documents", sa.Column("id", sa.String(36), primary_key=True), sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id"), nullable=False, index=True), sa.Column("title", sa.String(200), nullable=False), sa.Column("category", sa.String(40), nullable=False), sa.Column("visibility", sa.String(20), nullable=False), sa.Column("status", sa.String(20), nullable=False), sa.Column("current_version", sa.Integer(), nullable=False), sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("knowledge_versions", sa.Column("id", sa.String(36), primary_key=True), sa.Column("document_id", sa.String(36), sa.ForeignKey("knowledge_documents.id"), nullable=False, index=True), sa.Column("number", sa.Integer(), nullable=False), sa.Column("content", sa.Text(), nullable=False), sa.Column("source_reference", sa.String(1000), nullable=False), sa.Column("content_sha256", sa.String(64), nullable=False), sa.Column("author_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("reason", sa.Text(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint("document_id", "number"))
    op.create_table("knowledge_feedback", sa.Column("id", sa.String(36), primary_key=True), sa.Column("document_id", sa.String(36), sa.ForeignKey("knowledge_documents.id"), nullable=False, index=True), sa.Column("version", sa.Integer(), nullable=False), sa.Column("original_decision", sa.Text(), nullable=False), sa.Column("correction", sa.Text(), nullable=False), sa.Column("reason", sa.Text(), nullable=False), sa.Column("evidence", sa.Text(), nullable=False), sa.Column("status", sa.String(20), nullable=False), sa.Column("submitted_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("reviewed_by", sa.String(36), sa.ForeignKey("users.id")), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("knowledge_events", sa.Column("id", sa.String(36), primary_key=True), sa.Column("document_id", sa.String(36), sa.ForeignKey("knowledge_documents.id"), nullable=False, index=True), sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("event_type", sa.String(60), nullable=False), sa.Column("details", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("knowledge_events")
    op.drop_table("knowledge_feedback")
    op.drop_table("knowledge_versions")
    op.drop_table("knowledge_documents")
