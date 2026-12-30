"""Preserve the last release during earnings refresh."""
from alembic import op
import sqlalchemy as sa

revision = "20261230_earnings_dates"
down_revision = "20261230_work_leases"
branch_labels = None
depends_on = None


def upgrade():
    columns = sa.inspect(op.get_bind()).get_columns("earnings_calendar")
    if not any(c["name"] == "previous_report_date" for c in columns):
        op.add_column("earnings_calendar", sa.Column("previous_report_date", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("earnings_calendar", "previous_report_date")
