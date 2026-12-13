"""Persist human-verified duplicate relationships."""
from alembic import op
import sqlalchemy as sa
revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("issue_duplicates", sa.Column("id", sa.String(36), primary_key=True), sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id"), nullable=False, index=True), sa.Column("issue_id", sa.String(36), sa.ForeignKey("issues.id"), nullable=False, index=True), sa.Column("original_issue_id", sa.String(36), sa.ForeignKey("issues.id"), nullable=False), sa.Column("workflow_run_id", sa.String(36), sa.ForeignKey("workflow_runs.id"), nullable=False), sa.Column("confirmed_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("evidence", sa.Text(), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint("issue_id", "original_issue_id"))


def downgrade():
    op.drop_table("issue_duplicates")
