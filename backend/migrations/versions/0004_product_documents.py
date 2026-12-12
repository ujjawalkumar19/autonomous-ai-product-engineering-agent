"""Add immutable product document versions and review history."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("product_documents", sa.Column("id", sa.String(36), primary_key=True), sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id"), nullable=False, index=True), sa.Column("issue_id", sa.String(36), sa.ForeignKey("issues.id"), nullable=False, index=True), sa.Column("status", sa.String(32), nullable=False), sa.Column("current_version", sa.Integer(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("product_versions", sa.Column("id", sa.String(36), primary_key=True), sa.Column("document_id", sa.String(36), sa.ForeignKey("product_documents.id"), nullable=False, index=True), sa.Column("number", sa.Integer(), nullable=False), sa.Column("content", sa.JSON(), nullable=False), sa.Column("change_reason", sa.Text(), nullable=False), sa.Column("author_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint("document_id", "number"))
    op.create_table("product_events", sa.Column("id", sa.String(36), primary_key=True), sa.Column("document_id", sa.String(36), sa.ForeignKey("product_documents.id"), nullable=False, index=True), sa.Column("version", sa.Integer(), nullable=False), sa.Column("event_type", sa.String(64), nullable=False), sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("details", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("product_events")
    op.drop_table("product_versions")
    op.drop_table("product_documents")
