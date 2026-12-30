"""Fence overlapping work across processes with short-lived ownership tokens."""
from alembic import op
import sqlalchemy as sa

revision = "20261230_work_leases"
down_revision = "20261230_case_revision"
branch_labels = None
depends_on = None


def upgrade():
    if sa.inspect(op.get_bind()).has_table("work_leases"):
        return
    op.create_table(
        "work_leases",
        sa.Column("key", sa.String(200), primary_key=True),
        sa.Column("token", sa.String(32), nullable=False),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_work_leases_expires_at", "work_leases", ["expires_at"])


def downgrade():
    op.drop_table("work_leases")
