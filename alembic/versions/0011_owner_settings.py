"""«Bugun tugadi», отзывы, настройки сайта (тема, лимит на день) и выходные дни.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("products", sa.Column("sold_out_on", sa.Date(), nullable=True))
    op.create_table(
        "reviews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("author", sa.String(60), nullable=False),
        sa.Column("text", sa.String(400), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reviews")),
    )
    settings = op.create_table(
        "site_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("theme", sa.String(20), server_default="", nullable=False),
        sa.Column("day_limit", sa.Integer(), nullable=True),
        sa.CheckConstraint("id = 1", name=op.f("ck_site_settings_single_row")),
        sa.CheckConstraint(
            "day_limit IS NULL OR day_limit > 0", name=op.f("ck_site_settings_day_limit_positive")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_site_settings")),
    )
    # сейчас на сайте новогоднее оформление: оно и остаётся
    op.bulk_insert(settings, [{"id": 1, "theme": "new_year", "day_limit": None}])
    op.create_table(
        "closed_days",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("note", sa.String(100), nullable=True),
        sa.PrimaryKeyConstraint("day", name=op.f("pk_closed_days")),
    )


def downgrade() -> None:
    op.drop_table("closed_days")
    op.drop_table("site_settings")
    op.drop_table("reviews")
    op.drop_column("products", "sold_out_on")
