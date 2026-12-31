"""Protect active accounts from reminders; don't infer a visit from an old login."""
from alembic import op
import sqlalchemy as sa

revision = "20261231_foreground_visit"
down_revision = "20261231_useful_returns"
branch_labels = None
depends_on = None


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    if "last_foreground_at" not in existing:
        op.add_column("users", sa.Column("last_foreground_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("users", "last_foreground_at")
