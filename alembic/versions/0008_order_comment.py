"""Комментарий клиента к заказу.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("comment", sa.String(300)))


def downgrade() -> None:
    op.drop_column("orders", "comment")
