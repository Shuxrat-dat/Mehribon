"""филиалы, стоп-лист и заказы с сайта

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    branches = op.create_table(
        "branches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("address", sa.String(300), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("open_hour", sa.Integer(), nullable=False),
        sa.Column("close_hour", sa.Integer(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "open_hour >= 0 AND close_hour <= 23 AND open_hour < close_hour",
            name=op.f("ck_branches_hours"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_branches")),
    )
    op.create_table(
        "branch_stops",
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["branch_id"],
            ["branches.id"],
            name=op.f("fk_branch_stops_branch_id_branches"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_branch_stops_product_id_products"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("branch_id", "product_id", name=op.f("pk_branch_stops")),
    )
    op.add_column("orders", sa.Column("branch_id", sa.Integer(), nullable=True))
    op.add_column("orders", sa.Column("branch_name", sa.String(100), nullable=True))
    op.create_foreign_key(
        op.f("fk_orders_branch_id_branches"),
        "orders",
        "branches",
        ["branch_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_orders_branch_id"), "orders", ["branch_id"])
    op.alter_column("orders", "tg_user_id", existing_type=sa.BigInteger(), nullable=True)

    # действующее кафе: данные те же, что уже опубликованы на сайте
    op.bulk_insert(
        branches,
        [
            {
                "name": "Juma filiali",
                "address": "Pastdarg‘om tumani, Juma shahri",
                "phone": "+998870878282",
                "open_hour": 11,
                "close_hour": 23,
                "sort_order": 0,
                "is_active": True,
            }
        ],
    )


def downgrade() -> None:
    # если есть заказы с сайта, откат остановится здесь: молча удалять их нельзя
    op.alter_column("orders", "tg_user_id", existing_type=sa.BigInteger(), nullable=False)
    op.drop_index(op.f("ix_orders_branch_id"), "orders")
    op.drop_constraint(op.f("fk_orders_branch_id_branches"), "orders", type_="foreignkey")
    op.drop_column("orders", "branch_name")
    op.drop_column("orders", "branch_id")
    op.drop_table("branch_stops")
    op.drop_table("branches")
