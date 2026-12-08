"""курьеры и новые статусы заказа

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

OLD = ("new", "accepted", "rejected")
NEW = (*OLD, "preparing", "ready", "delivering", "done")


def _statuses(values: tuple[str, ...]) -> None:
    op.drop_constraint(op.f("ck_orders_status"), "orders", type_="check")
    listed = ", ".join(f"'{value}'" for value in values)
    op.create_check_constraint(op.f("ck_orders_status"), "orders", f"status IN ({listed})")


def upgrade() -> None:
    op.create_table(
        "couriers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("tg_user_id", sa.BigInteger(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["branch_id"],
            ["branches.id"],
            name=op.f("fk_couriers_branch_id_branches"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_couriers")),
        sa.UniqueConstraint("tg_user_id", name=op.f("uq_couriers_tg_user_id")),
    )
    op.add_column("orders", sa.Column("courier_id", sa.Integer(), nullable=True))
    op.add_column("orders", sa.Column("done_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        op.f("fk_orders_courier_id_couriers"),
        "orders",
        "couriers",
        ["courier_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_orders_courier_id"), "orders", ["courier_id"])
    _statuses(NEW)


def downgrade() -> None:
    # если есть заказы в новых статусах, откат остановится: молча менять их нельзя
    _statuses(OLD)
    op.drop_index(op.f("ix_orders_courier_id"), "orders")
    op.drop_constraint(op.f("fk_orders_courier_id_couriers"), "orders", type_="foreignkey")
    op.drop_column("orders", "done_at")
    op.drop_column("orders", "courier_id")
    op.drop_table("couriers")
