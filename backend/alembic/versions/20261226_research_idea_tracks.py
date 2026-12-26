"""Track filing figures per saved idea, separately from company follows."""
from alembic import op
import sqlalchemy as sa

revision = "20261226_research_idea_tracks"
down_revision = "20261226_saved_research_ideas"
branch_labels = None
depends_on = None


def upgrade():
    if sa.inspect(op.get_bind()).has_table("research_idea_tracks"):
        return
    uuid_type = sa.Uuid().with_variant(sa.String(36), "sqlite")
    op.create_table(
        "research_idea_tracks",
        sa.Column("idea_id", uuid_type, sa.ForeignKey("saved_research_ideas.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("ticker", sa.String(20), primary_key=True, index=True),
        sa.Column("cik", sa.String(10), nullable=False),
        sa.Column("reviewed", sa.JSON(), nullable=False),
        sa.Column("latest", sa.JSON(), nullable=True),
        sa.Column("notified", sa.JSON(), nullable=False),
        sa.Column("checked_at", sa.DateTime(), nullable=False),
        sa.Column("failed_at", sa.DateTime(), nullable=True),
    )


def downgrade():
    op.drop_table("research_idea_tracks")
