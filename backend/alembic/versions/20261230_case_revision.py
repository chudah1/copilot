"""Keep history but allow only one current reason per holding."""
from alembic import op
import sqlalchemy as sa

revision = "20261230_case_revision"
down_revision = "20261226_decision_metrics"
branch_labels = None
depends_on = None

CURRENT = "status IN ('draft', 'active', 'needs_review') AND invalidated_at IS NULL"


def upgrade():
    schema = sa.inspect(op.get_bind())
    if "case_changed_at" not in {col["name"] for col in schema.get_columns("theses")}:
        op.add_column("theses", sa.Column("case_changed_at", sa.DateTime(timezone=True), nullable=True))
    # Old clients could set a retired reason back to active without removing
    # the retirement stamp. Preserve its history and the original explanation.
    op.execute("""UPDATE theses SET status = 'invalidated'
                  WHERE invalidated_at IS NOT NULL AND status IN ('draft','active','needs_review')""")
    # Keep the case displayed by /current, breaking equal timestamps deterministically.
    op.execute(f"""
        WITH ranked AS (
            SELECT id, ROW_NUMBER() OVER (
                PARTITION BY holding_id ORDER BY created_at DESC, updated_at DESC, id DESC
            ) AS position FROM theses WHERE {CURRENT}
        )
        UPDATE theses SET status = 'invalidated', invalidated_at = CURRENT_TIMESTAMP,
            invalidation_reason = 'Superseded by a newer written case.'
        WHERE id IN (SELECT id FROM ranked WHERE position > 1)
    """)
    if "uq_current_thesis_per_holding" not in {i["name"] for i in schema.get_indexes("theses")}:
        op.create_index("uq_current_thesis_per_holding", "theses", ["holding_id"], unique=True,
                        postgresql_where=sa.text(CURRENT), sqlite_where=sa.text(CURRENT))


def downgrade():
    # Never reactivate historical reasons automatically.
    op.drop_index("uq_current_thesis_per_holding", table_name="theses")
    op.drop_column("theses", "case_changed_at")
