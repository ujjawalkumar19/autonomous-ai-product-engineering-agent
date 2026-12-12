"""Preserve stakeholder conflict claims and resolutions."""
from alembic import op
import sqlalchemy as sa
revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("product_conflicts", sa.Column("id", sa.String(36), primary_key=True), sa.Column("document_id", sa.String(36), sa.ForeignKey("product_documents.id"), nullable=False, index=True), sa.Column("version", sa.Integer(), nullable=False), sa.Column("section", sa.String(200), nullable=False), sa.Column("statement_a", sa.Text(), nullable=False), sa.Column("source_a", sa.String(320), nullable=False), sa.Column("statement_b", sa.Text(), nullable=False), sa.Column("source_b", sa.String(320), nullable=False), sa.Column("explanation", sa.Text(), nullable=False), sa.Column("status", sa.String(16), nullable=False), sa.Column("resolution", sa.Text()), sa.Column("resolved_by", sa.String(36), sa.ForeignKey("users.id")))


def downgrade():
    op.drop_table("product_conflicts")
