"""Extend optional browser measurements without enrolling existing visitors."""
from alembic import op
import sqlalchemy as sa

revision = "20261226_decision_metrics"
down_revision = "20261226_research_idea_tracks"
branch_labels = None
depends_on = None

columns = {
    "decision_metrics": sa.Boolean(),
    "profile": sa.String(20),
    **{key: sa.DateTime(timezone=True) for key in (
        "monitored_at", "evidence_reviewed_at", "decided_at", "followup_closed_at",
    )},
}


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("activations")}
    for name, kind in columns.items():
        if name not in existing:
            op.add_column("activations", sa.Column(name, kind, nullable=True))


def downgrade():
    for name in reversed(columns):
        op.drop_column("activations", name)
