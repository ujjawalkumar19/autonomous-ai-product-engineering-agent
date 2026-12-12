"""Store local engineering handoff drafts."""
from alembic import op
import sqlalchemy as sa
revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("product_tickets", sa.Column("id", sa.String(36), primary_key=True), sa.Column("document_id", sa.String(36), sa.ForeignKey("product_documents.id"), nullable=False, index=True), sa.Column("version", sa.Integer(), nullable=False), sa.Column("requirement_id", sa.String(80), nullable=False), sa.Column("title", sa.String(200), nullable=False), sa.Column("description", sa.Text(), nullable=False), sa.Column("acceptance_criteria", sa.JSON(), nullable=False), sa.Column("status", sa.String(32), nullable=False), sa.Column("external_url", sa.String(1000)), sa.UniqueConstraint("document_id", "version", "requirement_id"))


def downgrade():
    op.drop_table("product_tickets")
