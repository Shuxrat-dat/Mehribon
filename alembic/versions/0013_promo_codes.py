"""Промокоды и скидка в заказе.

Revision ID: 0013
Revises: 0012
"""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "promo_codes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(30), nullable=False),
        sa.Column("percent", sa.Integer(), nullable=True),
        sa.Column("amount", sa.Integer(), nullable=True),
        sa.Column("min_total", sa.Integer(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("used", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "(percent IS NULL) <> (amount IS NULL)", name=op.f("ck_promo_codes_one_kind")
        ),
        sa.CheckConstraint(
            "percent IS NULL OR percent BETWEEN 1 AND 90", name=op.f("ck_promo_codes_percent_range")
        ),
        sa.CheckConstraint(
            "amount IS NULL OR amount > 0", name=op.f("ck_promo_codes_amount_positive")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_promo_codes")),
        sa.UniqueConstraint("code", name=op.f("uq_promo_codes_code")),
    )
    op.add_column("orders", sa.Column("promo_code", sa.String(30), nullable=True))
    op.add_column("orders", sa.Column("discount", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("orders", "discount")
    op.drop_column("orders", "promo_code")
    op.drop_table("promo_codes")
