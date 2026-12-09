"""вход курьеров на сайт и передача их действий боту

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("couriers", sa.Column("login", sa.String(30), nullable=True))
    op.add_column("couriers", sa.Column("password_hash", sa.String(200), nullable=True))
    op.create_unique_constraint(op.f("uq_couriers_login"), "couriers", ["login"])
    # курьер может работать только через сайт, без Telegram
    op.alter_column("couriers", "tg_user_id", existing_type=sa.BigInteger(), nullable=True)
    op.add_column("orders", sa.Column("web_event", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("orders", "web_event")
    # курьеров без Telegram нельзя вернуть в старую схему: откат остановится, а не удалит их
    op.alter_column("couriers", "tg_user_id", existing_type=sa.BigInteger(), nullable=False)
    op.drop_constraint(op.f("uq_couriers_login"), "couriers", type_="unique")
    op.drop_column("couriers", "password_hash")
    op.drop_column("couriers", "login")
