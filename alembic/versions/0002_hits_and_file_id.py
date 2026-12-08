"""products: отметка «хит» и кеш Telegram file_id

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("is_hit", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("products", sa.Column("telegram_file_id", sa.String(200), nullable=True))


def downgrade() -> None:
    op.drop_column("products", "telegram_file_id")
    op.drop_column("products", "is_hit")
