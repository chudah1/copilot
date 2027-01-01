"""Keep server-compiled rules separate from client-supplied interpretation."""
from alembic import op
import sqlalchemy as sa

revision = "20270101_calculation_rules"
down_revision = "20261231_next_check"
branch_labels = None
depends_on = None


def upgrade():
    columns = sa.inspect(op.get_bind()).get_columns("theses")
    if "calculation_rules" not in {column["name"] for column in columns}:
        op.add_column("theses", sa.Column("calculation_rules", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("theses", "calculation_rules")
