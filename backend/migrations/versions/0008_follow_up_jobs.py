"""Persistent in-app follow-up jobs."""
from alembic import op
import sqlalchemy as sa
revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("follow_up_jobs", sa.Column("id", sa.String(36), primary_key=True), sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id"), nullable=False, index=True), sa.Column("issue_id", sa.String(36), sa.ForeignKey("issues.id"), nullable=False, index=True), sa.Column("recipient_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("message", sa.Text(), nullable=False), sa.Column("due_at", sa.DateTime(timezone=True), nullable=False, index=True), sa.Column("status", sa.String(20), nullable=False), sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("follow_up_jobs")
