"""Measure seven-day returns for first follows observed from this rollout."""
from alembic import op
import sqlalchemy as sa

revision = "20261222_follow_return"
down_revision = "20261219_activation"
branch_labels = None
depends_on = None


def upgrade():
    # Existing follows lack a full observation window. Leave them unmeasured.
    if "returned_after_follow" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("activations")}:
        op.add_column("activations", sa.Column("returned_after_follow", sa.Boolean(), nullable=True))


def downgrade():
    op.drop_column("activations", "returned_after_follow")
