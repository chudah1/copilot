"""Preserve the original broker listing and security identifiers on the next sync."""
from alembic import op
import sqlalchemy as sa

revision = "20261222_listing_identity"
down_revision = "20261222_follow_return"
branch_labels = None
depends_on = None


def upgrade():
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("holdings")}
    for name, size in (("broker_ticker", 64), ("isin", 12)):
        if name not in columns:
            op.add_column("holdings", sa.Column(name, sa.String(size), nullable=True))
    if "price_unit_verified" not in columns:
        op.add_column("holdings", sa.Column("price_unit_verified", sa.Boolean(), nullable=True))


def downgrade():
    op.drop_column("holdings", "price_unit_verified")
    op.drop_column("holdings", "isin")
    op.drop_column("holdings", "broker_ticker")
