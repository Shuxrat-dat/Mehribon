"""Состав и аллергены у товара, баннеры акций на главной.

Revision ID: 0012
Revises: 0011
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("ingredients", sa.Text(), nullable=True))
    op.add_column(
        "products",
        sa.Column("allergens", ARRAY(sa.String(20)), server_default="{}", nullable=False),
    )
    op.create_table(
        "banners",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(80), nullable=False),
        sa.Column("text", sa.String(200), nullable=True),
        sa.Column("image_path", sa.String(200), nullable=True),
        sa.Column("link", sa.String(200), nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_banners")),
    )


def downgrade() -> None:
    op.drop_table("banners")
    op.drop_column("products", "allergens")
    op.drop_column("products", "ingredients")
