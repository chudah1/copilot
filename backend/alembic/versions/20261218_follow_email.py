"""Keep delivery cursors separate from reviewed figures."""
from alembic import op
import sqlalchemy as sa

revision = "20261218_follow_email"
down_revision = "20261218_research_follows"
branch_labels = None
depends_on = None


def upgrade():
    if "notified" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("research_follows")}:
        op.add_column("research_follows", sa.Column("notified", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("research_follows", "notified")
