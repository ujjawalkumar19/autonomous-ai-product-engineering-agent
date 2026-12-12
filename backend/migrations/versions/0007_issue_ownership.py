"""Track requester, owner, verification evidence and in-app notifications."""
from alembic import op
import sqlalchemy as sa
revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("issues", sa.Column("requester_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True))
    op.add_column("issues", sa.Column("owner_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True))
    op.add_column("issues", sa.Column("verification_cycle", sa.Integer(), nullable=False, server_default="1"))
    op.create_table("issue_verifications", sa.Column("id", sa.String(36), primary_key=True), sa.Column("issue_id", sa.String(36), sa.ForeignKey("issues.id"), nullable=False, index=True), sa.Column("cycle", sa.Integer(), nullable=False), sa.Column("kind", sa.String(24), nullable=False), sa.Column("outcome", sa.String(32), nullable=False), sa.Column("evidence", sa.Text(), nullable=False), sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("in_app_notifications", sa.Column("id", sa.String(36), primary_key=True), sa.Column("organisation_id", sa.String(36), sa.ForeignKey("organisations.id"), nullable=False, index=True), sa.Column("issue_id", sa.String(36), sa.ForeignKey("issues.id"), nullable=False, index=True), sa.Column("recipient_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False, index=True), sa.Column("deduplication_key", sa.String(200), nullable=False), sa.Column("message", sa.Text(), nullable=False), sa.Column("read_at", sa.DateTime(timezone=True)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint("recipient_id", "deduplication_key"))


def downgrade():
    op.drop_table("in_app_notifications")
    op.drop_table("issue_verifications")
    op.drop_column("issues", "verification_cycle")
    op.drop_column("issues", "owner_id")
    op.drop_column("issues", "requester_id")
