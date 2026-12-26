"""Store private, point-in-time research ideas separately from follows."""
from alembic import op
import sqlalchemy as sa

revision = "20261226_saved_research_ideas"
down_revision = "20261222_listing_identity"
branch_labels = None
depends_on = None


def upgrade():
    if sa.inspect(op.get_bind()).has_table("saved_research_ideas"):
        return
    uuid_type = sa.Uuid().with_variant(sa.String(36), "sqlite")
    op.create_table(
        "saved_research_ideas",
        sa.Column("id", uuid_type, primary_key=True),
        sa.Column("user_id", uuid_type, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("question_key", sa.String(64), nullable=False),
        sa.Column("idea", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("user_id", "question_key", name="uq_saved_research_ideas_user_question"),
    )


def downgrade():
    op.drop_table("saved_research_ideas")
