"""Keep the last successful company comparison when a fresh check fails."""
from alembic import op
import sqlalchemy as sa

revision = "20261231_follow_failures"
down_revision = "20261231_foreground_visit"
branch_labels = None
depends_on = None


def upgrade():
    columns = sa.inspect(op.get_bind()).get_columns("research_follows")
    if "failed_at" not in {c["name"] for c in columns}:
        op.add_column("research_follows", sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("research_follows", "failed_at")
