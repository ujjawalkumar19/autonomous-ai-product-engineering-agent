"""Link automatic investigations idempotently to their source run."""
from alembic import op
import sqlalchemy as sa
revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("investigations", sa.Column("origin_run_id", sa.String(36), nullable=True))
    op.create_foreign_key("fk_investigations_origin_run", "investigations", "workflow_runs", ["origin_run_id"], ["id"])
    op.create_unique_constraint("uq_investigations_origin_run", "investigations", ["origin_run_id"])


def downgrade():
    op.drop_constraint("uq_investigations_origin_run", "investigations", type_="unique")
    op.drop_constraint("fk_investigations_origin_run", "investigations", type_="foreignkey")
    op.drop_column("investigations", "origin_run_id")
