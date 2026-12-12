"""Add approvals bound to a specific artifact digest."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("investigation_approvals", sa.Column("id", sa.String(36), primary_key=True), sa.Column("investigation_id", sa.String(36), sa.ForeignKey("investigations.id"), nullable=False, index=True), sa.Column("requested_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("action", sa.String(64), nullable=False), sa.Column("artifact_sha256", sa.String(64), nullable=False), sa.Column("status", sa.String(16), nullable=False), sa.Column("decided_by", sa.String(36), sa.ForeignKey("users.id")), sa.Column("comment", sa.Text()), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("investigation_approvals")
