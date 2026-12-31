"""Coarse opt-in return windows, separate from prior visitor cohorts."""
from alembic import op
import sqlalchemy as sa

revision = "20261231_useful_returns"
down_revision = "20261230_background_work"
branch_labels = None
depends_on = None

_COLUMNS = {
    "return_metrics": sa.Boolean(),
    "idea_followed_at": sa.DateTime(timezone=True),
    "follow_weeks": sa.Integer(),
    "idea_weeks": sa.Integer(),
    "save_weeks": sa.Integer(),
}


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("activations")}
    for name, kind in _COLUMNS.items():
        if name not in existing:
            op.add_column("activations", sa.Column(name, kind, nullable=True))


def downgrade():
    for name in reversed(_COLUMNS):
        op.drop_column("activations", name)
