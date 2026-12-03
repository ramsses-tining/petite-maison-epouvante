"""Schémas de création et de lecture des commandes."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class OrderItemCreate(BaseModel):
    """Quantité souhaitée pour un produit du catalogue."""

    product_id: UUID
    quantity: int = Field(ge=1, le=99)


class OrderCreate(BaseModel):
    """Demande de création d'une commande pour un magasin."""

    store_id: UUID
    items: list[OrderItemCreate] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def require_unique_products(self) -> "OrderCreate":
        """Refuser les lignes dupliquées pour un même produit."""
        product_ids = [item.product_id for item in self.items]
        if len(product_ids) != len(set(product_ids)):
            raise ValueError("Un produit ne peut apparaître qu'une seule fois dans la commande.")
        return self


class OrderItemRead(BaseModel):
    """Ligne de commande telle qu'enregistrée par le serveur."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    product_id: UUID
    product_sku: str = Field(validation_alias="sku_snapshot")
    product_name: str = Field(validation_alias="product_name_snapshot")
    unit_price: Decimal
    quantity: int
    line_total: Decimal


class OrderRead(BaseModel):
    """Commande et lignes visibles par son propriétaire."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    store_id: UUID
    status: str
    total_amount: Decimal
    currency: str
    created_at: datetime
    items: list[OrderItemRead]
