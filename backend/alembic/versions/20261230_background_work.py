"""Durable background jobs with expiring claims and active-key deduplication."""
from alembic import op
import sqlalchemy as sa

revision = "20261230_background_work"
down_revision = "20261230_email_outbox"
branch_labels = None
depends_on = None


def upgrade():
    if sa.inspect(op.get_bind()).has_table("background_work"):
        return
    uid = sa.Uuid().with_variant(sa.String(36), "sqlite")
    op.create_table(
        "background_work",
        sa.Column("id", uid, primary_key=True),
        sa.Column("key", sa.String(240), unique=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("user_id", uid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("holding_id", uid, sa.ForeignKey("holdings.id", ondelete="CASCADE")),
        sa.Column("thesis_id", uid, sa.ForeignKey("theses.id", ondelete="CASCADE")),
        sa.Column("revision", sa.DateTime(timezone=True)),
        sa.Column("period", sa.String(10)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("token", sa.String(32)),
    )
    op.create_index("ix_background_work_due", "background_work", ["status", "available_at"])


def downgrade():
    op.drop_table("background_work")
