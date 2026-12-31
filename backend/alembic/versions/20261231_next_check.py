"""One private next check per saved research idea or company follow."""
from alembic import op
import sqlalchemy as sa

revision = "20261231_next_check"
down_revision = "20261231_follow_failures"
branch_labels = None
depends_on = None

TABLES = ("research_follows", "saved_research_ideas")


def upgrade():
    inspector = sa.inspect(op.get_bind())
    for table in TABLES:
        if "next_check" not in {c["name"] for c in inspector.get_columns(table)}:
            op.add_column(table, sa.Column("next_check", sa.String(240), nullable=True))


def downgrade():
    for table in TABLES:
        op.drop_column(table, "next_check")
