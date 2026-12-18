"""Keep pre-purchase research and Google identities separate from holdings."""
from alembic import op
import sqlalchemy as sa

revision = "20261218_research_follows"
down_revision = "20260815_add_digest_reviewed_at"
branch_labels = None
depends_on = None


def upgrade():
    tables = sa.inspect(op.get_bind()).get_table_names()
    user_id_type = sa.Uuid().with_variant(sa.String(36), "sqlite")
    if "research_follows" not in tables:
        op.create_table(
            "research_follows",
            sa.Column("user_id", user_id_type, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("ticker", sa.String(20), primary_key=True),
            sa.Column("company_name", sa.String(255), nullable=False),
            sa.Column("questions", sa.JSON(), nullable=False),
            sa.Column("reviewed", sa.JSON(), nullable=False),
            sa.Column("latest", sa.JSON(), nullable=False),
            sa.Column("checked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
    if "google_identities" not in tables:
        op.create_table(
            "google_identities",
            sa.Column("subject", sa.String(255), primary_key=True),
            sa.Column("user_id", user_id_type, sa.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False),
        )


def downgrade():
    op.drop_table("google_identities")
    op.drop_table("research_follows")
