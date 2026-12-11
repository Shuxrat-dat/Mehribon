"""Поводы у товаров (день рождения, свадьба...): подбор в каталоге.

Revision ID: 0010
Revises: 0009
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("occasions", ARRAY(sa.String(20)), server_default="{}", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("products", "occasions")
