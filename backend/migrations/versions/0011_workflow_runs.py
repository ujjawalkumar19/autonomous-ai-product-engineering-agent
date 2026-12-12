"""Persist orchestrator runs and their outcomes."""
from alembic import op
import sqlalchemy as sa
revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("workflow_runs", sa.Column("id", sa.String(36), primary_key=True), sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id"), nullable=False, index=True), sa.Column("issue_id", sa.String(36), sa.ForeignKey("issues.id"), nullable=False, index=True), sa.Column("conversation_id", sa.String(36), sa.ForeignKey("conversations.id"), nullable=False), sa.Column("requested_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("status", sa.String(32), nullable=False), sa.Column("outcome", sa.JSON(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("workflow_runs")
