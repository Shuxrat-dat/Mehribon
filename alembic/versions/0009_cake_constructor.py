"""3D-конструктор тортов: элементы с ценами, сохранённые дизайны, ссылка из заказа.

Цены ниже тестовые (DEMO): настоящие задаются в админке, раздел «Konstruktor».

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

# kind: (key, name, DEMO-цена)
OPTIONS = {
    "shape": [("round", "Dumaloq", 0), ("square", "Kvadrat", 20000), ("heart", "Yurak", 30000)],
    "size": [
        ("16", "16 sm", 0),
        ("20", "20 sm", 30000),
        ("24", "24 sm", 60000),
        ("28", "28 sm", 90000),
    ],
    "tiers": [("1", "1 qavat", 0), ("2", "2 qavat", 80000), ("3", "3 qavat", 160000)],
    "color": [
        ("#fbf4e8", "Oq", 0),
        ("#f4b6c2", "Pushti", 0),
        ("#b3122f", "Qizil", 0),
        ("#5a3321", "Shokolad", 0),
        ("#e5cfa8", "Bej", 0),
        ("#b8e0c8", "Yalpiz", 0),
        ("#a9cbe8", "Ko‘k", 0),
        ("#c3a9dd", "Binafsha", 0),
        ("custom", "O‘z rangi", 10000),
    ],
    "coating": [
        ("smooth", "Silliq", 0),
        ("buttercream", "Moyli krem", 10000),
        ("glaze", "Shokolad glazur", 20000),
        ("drip", "Oqma (drip)", 30000),
        ("ruffled", "Burmali krem", 25000),
        ("textured", "Fakturali", 15000),
    ],
    "candle": [
        ("plain", "Oddiy", 2000),
        ("gold", "Oltin", 4000),
        ("silver", "Kumush", 4000),
        ("color", "Rangli", 3000),
        ("digit", "Raqam", 8000),
        ("star", "Yulduz", 5000),
        ("heart", "Yurak", 5000),
    ],
    "item": [
        ("strawberry", "Qulupnay", 5000),
        ("raspberry", "Malina", 5000),
        ("blueberry", "Chernika", 4000),
        ("cherry", "Gilos", 5000),
        ("kiwi", "Kivi", 4000),
        ("banana", "Banan", 3000),
        ("ball", "Sharcha", 3000),
        ("curl", "Jingalak", 4000),
        ("choco_heart", "Yurakcha", 4000),
        ("shard", "Plitka bezak", 6000),
        ("flower", "Gul", 8000),
        ("pearls", "Marvarid", 3000),
        ("sprinkles", "Sepma", 3000),
        ("macaron", "Makaron", 8000),
        ("rosette", "Krem atirgul", 5000),
        ("leaf", "Oltin barg", 10000),
        ("topper", "Topper", 15000),
    ],
    "position": [
        ("center", "Ustida, markazda", 15000),
        ("edge", "Ustida, chetda", 15000),
        ("side", "Old tomonda", 20000),
        ("diagonal", "Diagonal", 20000),
        ("curved", "Yoy bo‘ylab", 20000),
        ("plaque", "Shokolad taxtacha", 25000),
    ],
    "font": [
        ("Great Vibes", "Nafis", 0),
        ("Playfair Display", "Klassik", 0),
        ("Montserrat", "Zamonaviy", 0),
        ("Caveat", "Qo‘lyozma", 0),
        ("Oswald", "Qalin", 0),
        ("Dancing Script", "Romantik", 0),
    ],
}


def upgrade() -> None:
    options = op.create_table(
        "cake_options",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("key", sa.String(40), nullable=False),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("price", sa.Integer(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.CheckConstraint("price >= 0", name=op.f("ck_cake_options_price_not_negative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cake_options")),
        sa.UniqueConstraint("kind", "key", name=op.f("uq_cake_options_kind")),
    )
    op.bulk_insert(
        options,
        [
            {
                "kind": kind,
                "key": key,
                "name": name,
                "price": price,
                "sort_order": order,
                "is_active": True,
            }
            for kind, rows in OPTIONS.items()
            for order, (key, name, price) in enumerate(rows)
        ],
    )
    op.create_table(
        "cake_designs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("preview_path", sa.String(200)),
        sa.Column("name", sa.String(60)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_cake_designs_product_id_products"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cake_designs")),
    )
    op.create_index(op.f("ix_cake_designs_product_id"), "cake_designs", ["product_id"])
    op.add_column("order_items", sa.Column("design_id", sa.Uuid()))
    op.add_column("order_items", sa.Column("design_summary", sa.String(320)))
    op.create_foreign_key(
        op.f("fk_order_items_design_id_cake_designs"),
        "order_items",
        "cake_designs",
        ["design_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_order_items_design_id_cake_designs"), "order_items", type_="foreignkey"
    )
    op.drop_column("order_items", "design_summary")
    op.drop_column("order_items", "design_id")
    op.drop_table("cake_designs")
    op.drop_table("cake_options")
