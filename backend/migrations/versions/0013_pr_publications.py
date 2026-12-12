"""Persist approved and resumable GitHub publication state."""
from alembic import op
import sqlalchemy as sa
revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("pull_request_publications", sa.Column("id", sa.String(36), primary_key=True), sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id"), nullable=False, index=True), sa.Column("issue_id", sa.String(36), sa.ForeignKey("issues.id"), nullable=False, index=True), sa.Column("investigation_id", sa.String(36), sa.ForeignKey("investigations.id"), nullable=False, index=True), sa.Column("patch_sha256", sa.String(64), nullable=False), sa.Column("attempt_number", sa.Integer(), nullable=False), sa.Column("repository", sa.String(200), nullable=False), sa.Column("base_branch", sa.String(200), nullable=False), sa.Column("branch", sa.String(200), nullable=False), sa.Column("base_sha", sa.String(64)), sa.Column("commit_sha", sa.String(64)), sa.Column("pr_number", sa.Integer()), sa.Column("pr_url", sa.String(1000)), sa.Column("pr_state", sa.String(16)), sa.Column("pr_merged", sa.Boolean()), sa.Column("status", sa.String(32), nullable=False), sa.Column("requested_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("approved_by", sa.String(36), sa.ForeignKey("users.id")), sa.Column("review_note", sa.Text()), sa.Column("error", sa.Text()), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint("investigation_id", "patch_sha256"))


def downgrade():
    op.drop_table("pull_request_publications")
