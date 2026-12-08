"""координаты филиалов и заказов, стоимость доставки

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("branches", "orders"):
        op.add_column(table, sa.Column("lat", sa.Float(), nullable=True))
        op.add_column(table, sa.Column("lon", sa.Float(), nullable=True))
    op.add_column("orders", sa.Column("distance_m", sa.Integer(), nullable=True))
    op.add_column("orders", sa.Column("delivery_fee", sa.Integer(), nullable=True))
    # DEMO: примерно центр города Джума. Точную точку кафе задайте в админке.
    op.execute("UPDATE branches SET lat = 39.716, lon = 66.664 WHERE name = 'Juma filiali'")


def downgrade() -> None:
    op.drop_column("orders", "delivery_fee")
    op.drop_column("orders", "distance_m")
    for table in ("orders", "branches"):
        op.drop_column(table, "lon")
        op.drop_column(table, "lat")
