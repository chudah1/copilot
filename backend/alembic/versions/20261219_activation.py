"""First-party activation milestones, separate from accounts and holdings."""
from alembic import op
import sqlalchemy as sa

revision = "20261219_activation"
down_revision = "20261218_follow_email"
branch_labels = None
depends_on = None


def upgrade():
    if sa.inspect(op.get_bind()).has_table("activations"):
        return
    op.create_table(
        "activations",
        sa.Column("visitor_id", sa.Uuid().with_variant(sa.String(36), "sqlite"), primary_key=True),
        sa.Column("visited_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("research_started_at", sa.DateTime(timezone=True)),
        sa.Column("report_at", sa.DateTime(timezone=True)),
        sa.Column("follow_auth_at", sa.DateTime(timezone=True)),
        sa.Column("signed_up_at", sa.DateTime(timezone=True)),
        sa.Column("followed_at", sa.DateTime(timezone=True)),
        sa.Column("reason_saved_at", sa.DateTime(timezone=True)),
        sa.Column("returned_at", sa.DateTime(timezone=True)),
        sa.Column("returned_after_save_at", sa.DateTime(timezone=True)),
    )


def downgrade():
    op.drop_table("activations")
