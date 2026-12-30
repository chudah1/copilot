"""Persist email intent atomically with its origin."""
from alembic import op
import sqlalchemy as sa

revision = "20261230_email_outbox"
down_revision = "20261230_earnings_dates"
branch_labels = None
depends_on = None


def upgrade():
    if sa.inspect(op.get_bind()).has_table("email_outbox"):
        return
    uid = sa.Uuid().with_variant(sa.String(36), "sqlite")
    op.create_table(
        "email_outbox",
        sa.Column("id", uid, primary_key=True),
        sa.Column("key", sa.String(200), nullable=False, unique=True),
        sa.Column("user_id", uid, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("event_id", uid, sa.ForeignKey("monitoring_events.id", ondelete="CASCADE")),
        sa.Column("digest_id", uid, sa.ForeignKey("digests.id", ondelete="CASCADE")),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_email_outbox_due", "email_outbox", ["status", "available_at"])


def downgrade():
    op.drop_table("email_outbox")
