"""Add an auditable stock movement ledger.

Revision ID: 0004_stock_movement_ledger
Revises: 0003_create_orders
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_stock_movement_ledger"
down_revision: Union[str, None] = "0003_create_orders"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Créer le journal puis initialiser les lignes de stock absentes à zéro."""
    op.create_table(
        "stock_movements",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("store_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("product_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("quantity_before", sa.Integer(), nullable=False),
        sa.Column("quantity_after", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=False),
        sa.Column("actor_sub", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("delta <> 0", name="ck_stock_movements_delta_non_zero"),
        sa.CheckConstraint(
            "quantity_before >= 0",
            name="ck_stock_movements_quantity_before_non_negative",
        ),
        sa.CheckConstraint(
            "quantity_after >= 0",
            name="ck_stock_movements_quantity_after_non_negative",
        ),
        sa.CheckConstraint(
            "quantity_after = quantity_before + delta",
            name="ck_stock_movements_quantity_consistent",
        ),
        sa.ForeignKeyConstraint(
            ["store_id"],
            ["stores.id"],
            name="fk_stock_movements_store_id_stores",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name="fk_stock_movements_product_id_products",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_stock_movements_store_product_created",
        "stock_movements",
        ["store_id", "product_id", "created_at"],
    )

    # Les anciens produits/magasins peuvent ne pas encore avoir de ligne dédiée.
    # Les lignes manquantes sont initialisées à zéro, sans changer les quantités existantes.
    op.execute(
        """
        INSERT INTO store_stocks (store_id, product_id, quantity)
        SELECT stores.id, products.id, 0
        FROM stores
        CROSS JOIN products
        LEFT JOIN store_stocks
          ON store_stocks.store_id = stores.id
         AND store_stocks.product_id = products.id
        WHERE store_stocks.store_id IS NULL
        """
    )


def downgrade() -> None:
    """Supprimer le journal d'audit sans toucher aux quantités de stock."""
    op.drop_index("ix_stock_movements_store_product_created", table_name="stock_movements")
    op.drop_table("stock_movements")
